"""Testes offline do Reranking em 2 etapas e recalibração de limiar (TASK-F3-15 / #84)."""

from __future__ import annotations

import hashlib
import math
from typing import Any

import pytest

from src.data_pipeline.reranker import (
    BIENCODER_GUARDRAIL_THRESHOLD,
    DEFAULT_RERANKER_ALPHA,
    DEFAULT_RERANKER_CANDIDATES,
    DEFAULT_RERANKER_MODEL,
    RERANKER_GUARDRAIL_THRESHOLD,
    get_reranker_alpha,
    get_reranker_candidates,
    is_reranker_enabled,
    rerank_hits,
    resolve_guardrail_threshold,
    sigmoid,
)
from src.data_pipeline.retrieval import SearchHit, search


class FakeReranker:
    """Double determinístico que pontua pares (query, text) por termos-alvo."""

    def __init__(
        self, target_keyword: str, *, high_logit: float = 4.0, low_logit: float = -4.0
    ) -> None:
        self.target_keyword = target_keyword.lower()
        self.high_logit = high_logit
        self.low_logit = low_logit
        self.calls: list[list[tuple[str, str]]] = []

    def predict(
        self, sentences: list[tuple[str, str]], /, **_kwargs: Any
    ) -> list[float]:
        self.calls.append(list(sentences))
        return [
            self.high_logit if self.target_keyword in text.lower() else self.low_logit
            for _, text in sentences
        ]


class FakeEmbedder:
    """Bag-of-words determinístico de 384 dimensões para Qdrant em memória."""

    def encode(self, sentences: list[str], **_kwargs: Any) -> list[list[float]]:
        vectors: list[list[float]] = []
        for sentence in sentences:
            vec = [0.0] * 384
            for word in sentence.lower().split():
                clean = word.strip(".,?!:;")
                vec[int(hashlib.md5(clean.encode()).hexdigest(), 16) % 384] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


def test_sigmoid_handles_extreme_logits_and_rejects_non_finite():
    assert sigmoid(0.0) == pytest.approx(0.5)
    assert 0.99 < sigmoid(10.0) <= 1.0
    assert 0.0 <= sigmoid(-10.0) < 0.01
    assert sigmoid(1000.0) == pytest.approx(1.0)
    assert sigmoid(-1000.0) == pytest.approx(0.0)

    with pytest.raises(ValueError):
        sigmoid(float("nan"))
    with pytest.raises(ValueError):
        sigmoid(float("inf"))


def test_rerank_hits_promotes_deep_candidate_and_preserves_provenance():
    candidates = [
        SearchHit(
            score=0.72 - idx * 0.02,
            source=f"data/samples/doc_{idx}.pdf",
            text=f"Trecho genérico número {idx}.",
            task_type="texto",
            chunk_index=idx,
            source_id=f"doc_{idx}",
            title=f"Doc {idx}",
            page_or_time=f"p. {idx + 1}",
            corpus_scope="institutional",
            ingestion_version="3.0.2",
        )
        for idx in range(10)
    ]
    # Candidato na posição 8 (rank #9) contém a evidência exata procurada.
    candidates[8] = SearchHit(
        score=0.54,
        source="data/samples/edital_residencia_02.pdf",
        text="A frequência mínima exigida nas atividades presenciais é de 90%.",
        task_type="texto",
        chunk_index=12,
        source_id="edital_residencia_02",
        title="Edital Residencia 02",
        page_or_time="p. 5",
        corpus_scope="institutional",
        ingestion_version="3.0.2",
    )

    reranker = FakeReranker("90%")
    top3 = rerank_hits(
        "Qual é a frequência mínima presencial?",
        candidates,
        reranker,
        top_k=3,
        alpha=0.50,
    )

    assert len(reranker.calls) == 1
    assert len(reranker.calls[0]) == 10
    assert len(top3) == 3
    assert top3[0].source_id == "edital_residencia_02"
    assert top3[0].page_or_time == "p. 5"
    assert top3[0].chunk_index == 12
    assert 0.0 <= top3[0].score <= 1.0
    assert top3[0].score >= top3[1].score >= top3[2].score
    assert rerank_hits("vazia", [], reranker) == []


def test_search_two_stage_qdrant_in_memory():
    qdrant_client = pytest.importorskip("qdrant_client")
    from qdrant_client import models

    client = qdrant_client.QdrantClient(":memory:")
    embedder = FakeEmbedder()
    collection = "test_two_stage"
    try:
        client.create_collection(
            collection,
            vectors_config=models.VectorParams(
                size=384, distance=models.Distance.COSINE
            ),
        )
        docs = [
            (
                "edital_01.pdf",
                "Regulamento geral sobre bolsa mensal e termo de concessão.",
            ),
            (
                "edital_02.pdf",
                "Regulamento sobre equipamentos e devolução no laboratório.",
            ),
            (
                "edital_03.pdf",
                "Regulamento sobre advertências e desligamento do programa.",
            ),
            ("edital_04.pdf", "Regulamento sobre calendário de entregas mensais."),
            (
                "edital_05.pdf",
                "Regulamento sobre aviso prévio de trinta dias para rescisão.",
            ),
        ]
        vectors = embedder.encode([text for _, text in docs])
        client.upsert(
            collection,
            points=[
                models.PointStruct(
                    id=i,
                    vector=vec,
                    payload={
                        "text": text,
                        "source": f"data/samples/{src}",
                        "task_type": "texto",
                        "chunk_index": 0,
                        "source_id": src.replace(".pdf", ""),
                        "page_or_time": f"p. {i + 1}",
                    },
                )
                for i, ((src, text), vec) in enumerate(zip(docs, vectors, strict=True))
            ],
        )

        reranker = FakeReranker("trinta dias")
        hits = search(
            client,
            embedder,
            "Qual o prazo de aviso prévio de rescisão?",
            top_k=3,
            collection=collection,
            reranker=reranker,
            candidate_k=10,
            fusion_alpha=0.50,
        )
        assert len(hits) == 3
        assert hits[0].source.endswith("edital_05.pdf")
        assert hits[0].page_or_time == "p. 5"
        assert len(reranker.calls[0]) == 5
    finally:
        client.close()


def test_env_configuration_and_recalibrated_threshold(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("VEZO_ENABLE_RERANKER", raising=False)
    monkeypatch.delenv("VEZO_RERANKER_THRESHOLD", raising=False)
    monkeypatch.delenv("VEZO_RERANKER_CANDIDATES", raising=False)
    monkeypatch.delenv("VEZO_RERANKER_ALPHA", raising=False)

    assert is_reranker_enabled() is False
    assert (
        resolve_guardrail_threshold(reranker_enabled=False)
        == BIENCODER_GUARDRAIL_THRESHOLD
    )
    assert (
        resolve_guardrail_threshold(reranker_enabled=True)
        == RERANKER_GUARDRAIL_THRESHOLD
    )
    assert get_reranker_candidates() == DEFAULT_RERANKER_CANDIDATES
    assert get_reranker_alpha() == DEFAULT_RERANKER_ALPHA

    monkeypatch.setenv("VEZO_ENABLE_RERANKER", "true")
    monkeypatch.setenv("VEZO_RERANKER_THRESHOLD", "0.28")
    monkeypatch.setenv("VEZO_RERANKER_CANDIDATES", "12")
    monkeypatch.setenv("VEZO_RERANKER_ALPHA", "0.60")

    assert is_reranker_enabled() is True
    assert resolve_guardrail_threshold(reranker_enabled=True) == pytest.approx(0.28)
    assert get_reranker_candidates() == 12
    assert get_reranker_alpha() == pytest.approx(0.60)


def test_multiagent_guardrail_preserves_zero_llm_abstention_with_reranker_threshold():
    pytest.importorskip("pydantic")

    from src.agents.analysis_planning_agent import AnalysisPlanningAgent
    from src.agents.demo import SimulatedLLM, demo_request
    from src.agents.orchestrator import ABSTENTION, MultiAgentOrchestrator
    from src.agents.research_agent import ResearchAgent
    from src.agents.schemas import EvidenceChunk
    from src.agents.validation_agent import ValidationAgent

    class CalibratedRerankedRetriever:
        def retrieve(self, question: str) -> list[EvidenceChunk]:
            if "Medicina" in question:
                # Score típico de GS-12 pós-fusão (0.2166 < 0.24)
                return [
                    EvidenceChunk(
                        source_id="C1",
                        source="perfis_rotina_forms.txt",
                        text="Perfil sem relação com vestibular.",
                        score=0.2166,
                    )
                ]
            return [
                EvidenceChunk(
                    source_id="C1",
                    source="edital_residencia_02.pdf",
                    text="Frequência mínima presencial de 90% nas atividades formativas.",
                    score=0.72,
                )
            ]

    llm = SimulatedLLM()
    orch = MultiAgentOrchestrator(
        ResearchAgent(
            CalibratedRerankedRetriever(),
            llm,
            threshold=RERANKER_GUARDRAIL_THRESHOLD,
        ),
        AnalysisPlanningAgent(llm),
        ValidationAgent(llm),
        llm,
        mode="simulated",
        config={
            "reranker": DEFAULT_RERANKER_MODEL,
            "threshold": RERANKER_GUARDRAIL_THRESHOLD,
        },
    )

    oos = orch.run(demo_request("fora_dominio"))
    assert oos.status == "abstained"
    assert oos.metrics.llm_calls == 0
    assert oos.final_answer == ABSTENTION

    factual = orch.run(demo_request("documental"))
    assert factual.status == "completed"
    assert factual.metrics.llm_calls >= 1


def test_mlflow_eval_params_records_reranker_metadata():
    from scripts.evaluate_rag import build_mlflow_eval_params

    params = build_mlflow_eval_params(
        [{"ingestion_version": "3.0.2"}],
        reranker=DEFAULT_RERANKER_MODEL,
        threshold=RERANKER_GUARDRAIL_THRESHOLD,
        candidate_k=10,
        fusion_alpha=0.50,
        dataset="golden_set",
    )
    assert params["reranker"] == DEFAULT_RERANKER_MODEL
    assert params["threshold"] == pytest.approx(RERANKER_GUARDRAIL_THRESHOLD)
    assert params["candidate_k"] == 10
    assert params["fusion_alpha"] == pytest.approx(0.50)
    assert params["dataset"] == "golden_set"
