"""Script de Avaliação Formal de Retrieval (Evaluation Benchmark Completo)."""

import argparse
import json
import os
import sys
import time
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.data_pipeline.reranker import (  # noqa: E402
    BIENCODER_GUARDRAIL_THRESHOLD,
    DEFAULT_RERANKER_ALPHA,
    DEFAULT_RERANKER_CANDIDATES,
    DEFAULT_RERANKER_MODEL,
    RERANKER_GUARDRAIL_THRESHOLD,
    load_reranker,
    rerank_hits,
)
from src.data_pipeline.retrieval import SearchHit  # noqa: E402
from src.mlops.tracker import get_default_tracker  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning, module="qdrant_client")

QDRANT_HOST = "localhost"
QDRANT_PORT = 6333
COLLECTION_NAME = "rotina_estudante_multimodal"
MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

# Limiar de similaridade para considerar uma resposta confiável (Confidence Threshold)
SIMILARITY_THRESHOLD = 0.50

VERIFIED_METADATA_FIELDS = (
    "ingestion_version",
    "chunk_strategy",
    "chunk_size",
    "chunk_overlap",
)


def extract_verified_collection_metadata(
    payloads: Sequence[dict[str, Any]],
) -> dict[str, str]:
    """Deriva parâmetros de indexação apenas de metadados reais gravados na coleção.

    Nunca confia em variáveis de ambiente de execução (`VEZO_CHUNK_*`): se o campo
    não estiver gravado nos pontos inspecionados, registra `"unknown"`; se houver
    valores conflitantes na mesma coleção, registra `"mixed"`.
    """
    verified: dict[str, str] = {}
    for field in VERIFIED_METADATA_FIELDS:
        observed: set[str] = set()
        for payload in payloads:
            raw = payload.get(field)
            if raw is None:
                continue
            val = str(raw).strip()
            if val:
                observed.add(val)
        if not observed:
            verified[field] = "unknown"
        elif len(observed) == 1:
            verified[field] = next(iter(observed))
        else:
            verified[field] = "mixed"
    return verified


def build_mlflow_eval_params(
    payloads: Sequence[dict[str, Any]],
    *,
    embedding_model: str = MODEL_NAME,
    collection: str = COLLECTION_NAME,
    top_k: int = 3,
    threshold: float = SIMILARITY_THRESHOLD,
    reranker: str = "none",
    candidate_k: int | None = None,
    fusion_alpha: float | None = None,
    dataset: str | None = None,
) -> dict[str, Any]:
    """Monta parâmetros auditáveis do benchmark a partir da coleção e execução reais."""
    meta = extract_verified_collection_metadata(payloads)
    params: dict[str, Any] = {
        "embedding_model": embedding_model,
        "collection": collection,
        "ingestion_version": meta["ingestion_version"],
        "chunk_strategy": meta["chunk_strategy"],
        "chunk_size": meta["chunk_size"],
        "chunk_overlap": meta["chunk_overlap"],
        "top_k": top_k,
        "threshold": threshold,
        "reranker": reranker,
    }
    if candidate_k is not None:
        params["candidate_k"] = candidate_k
    if fusion_alpha is not None:
        params["fusion_alpha"] = fusion_alpha
    if dataset is not None:
        params["dataset"] = dataset
    return params


EVAL_DATASET = [
    # --- BLOCO A: HOMOLOGAÇÃO FUNCIONAL MULTIMODAL ---
    {
        "query": "Quais são as regras de frequência e bolsa da residência?",
        "expected_source": "edital_residencia_02.pdf",
        "expected_keywords": ["responsabilidades", "bolsa", "frequência", "cumprir"],
        "category": "Regras Formais / Bolsa",
        "is_negative": False,
    },
    {
        "query": "Quais são as regras para retirada e devolução de equipamentos?",
        "expected_source": "edital_residencia_02.pdf",
        "expected_keywords": ["retirada", "devolução", "equipamento", "avaria"],
        "category": "Regras Formais / Equipamentos",
        "is_negative": False,
    },
    {
        "query": "Quantas advertências levam ao desligamento da residência?",
        "expected_source": "edital_residencia_02.pdf",
        "expected_keywords": ["advertências", "desligado", "limite"],
        "category": "Regras Formais / Sanções",
        "is_negative": False,
    },
    {
        "query": "Quando é a aula de Econometria?",
        "expected_source": "perfis_rotina_forms.txt",
        "expected_keywords": ["Econometria", "08h às 09h50", "Ter/Qui"],
        "category": "Horários / Disciplinas",
        "is_negative": False,
    },
    {
        "query": "Quais dias o aluno vai para a academia e pratica exercícios?",
        "expected_source": "audio_rotina_03.wav",
        "expected_keywords": ["academia", "noite", "rotina"],
        "category": "Rotina Pessoal / Áudio",
        "is_negative": False,
    },
    {
        "query": "Como o estudante divide a rotina matinal com a residência e tarefas?",
        "expected_source": "audio_rotina_01.ogg",
        "expected_keywords": ["seis horas", "manhã", "residência"],
        "category": "Rotina Pessoal / Áudio",
        "is_negative": False,
    },
    {
        "query": "Componentes curriculares do tipo atividade exigem dedicação integral?",
        "expected_source": "grade_aluno_06.jpg",
        "expected_keywords": ["dedicação", "período integral", "atividade"],
        "category": "Grades / Avisos / OCR",
        "is_negative": False,
    },
    {
        "query": "Como funciona o revezamento dos monitores nas aulas práticas?",
        "expected_source": "comunicado_monitoria_05.jpg",
        "expected_keywords": ["revezar", "aulas práticas", "monitores"],
        "category": "Grades / Avisos / OCR",
        "is_negative": False,
    },
    # --- BLOCO B: ROBUSTEZ, PARÁFRASE E CASO NEGATIVO (ANTI-OVERFITTING) ---
    {
        "query": (
            "Disciplinas classificadas como atividades precisam de dedicação "
            "integral mesmo sem horário fixo?"
        ),
        "expected_source": "grade_aluno_06.jpg",
        "expected_keywords": ["dedicação", "período integral"],
        "category": "Robustez / Paráfrase OCR",
        "is_negative": False,
    },
    {
        "query": "Em quais dias da semana tem treino de musculação ou esportes?",
        "expected_source": "audio_rotina_03.wav",
        "expected_keywords": ["academia", "noite"],
        "category": "Robustez / Paráfrase Áudio",
        "is_negative": False,
    },
    {
        "query": "Qual o maior gargalo relatado na gestão da rotina do aluno?",
        "expected_source": "perfis_rotina_forms.txt",
        "expected_keywords": ["gargalo", "conflito", "rotina"],
        "category": "Robustez / Formulários",
        "is_negative": False,
    },
    {
        "query": "Qual é a nota de corte do vestibular de Medicina da UnB?",
        "expected_source": None,
        "expected_keywords": [],
        "category": "Caso Negativo / Fora de Escopo",
        "is_negative": True,
    },
]


def _load_eval_items(dataset: str) -> list[dict[str, Any]]:
    if dataset == "sprint2":
        return [
            {
                "query_id": f"EV-{idx:02d}",
                "query": item["query"],
                "expected_sources": (
                    [item["expected_source"]] if item["expected_source"] else []
                ),
                "expected_keywords": item["expected_keywords"],
                "category": item["category"],
                "is_negative": item["is_negative"],
            }
            for idx, item in enumerate(EVAL_DATASET, start=1)
        ]

    golden_path = PROJECT_ROOT / "tests" / "benchmark_llm_rag_queries.json"
    raw = json.loads(golden_path.read_text(encoding="utf-8"))
    return [
        {
            "query_id": q["query_id"],
            "query": q["question"],
            "expected_sources": list(q.get("accepted_sources") or []),
            "expected_keywords": list(q.get("expected_keywords") or []),
            "category": q.get("category", "Golden Set"),
            "is_negative": bool(q.get("out_of_domain", False)),
        }
        for q in raw["queries"]
    ]


def run_evaluation(
    *,
    use_reranker: bool = False,
    reranker_model: str = DEFAULT_RERANKER_MODEL,
    candidate_k: int = DEFAULT_RERANKER_CANDIDATES,
    fusion_alpha: float = DEFAULT_RERANKER_ALPHA,
    threshold: float | None = None,
    dataset: str = "sprint2",
    qdrant_path: Path | None = None,
    output_path: Path = Path("reports/evaluation_summary.json"),
    run_name: str | None = None,
) -> dict[str, Any]:
    from qdrant_client import QdrantClient
    from sentence_transformers import SentenceTransformer

    effective_threshold = (
        threshold
        if threshold is not None
        else (
            RERANKER_GUARDRAIL_THRESHOLD
            if use_reranker
            else BIENCODER_GUARDRAIL_THRESHOLD
        )
    )
    reranker_label = reranker_model if use_reranker else "none"
    eval_items = _load_eval_items(dataset)

    print("=" * 75)
    print("   BENCHMARK FORMAL DE RETRIEVAL — HOMOLOGAÇÃO & ROBUSTEZ")
    print(f"   Coleção: {COLLECTION_NAME} | Modelo: {MODEL_NAME}")
    print(
        f"   Dataset: {dataset} | Reranker: {reranker_label} | "
        f"Threshold: {effective_threshold:.2f}"
    )
    print("=" * 75)

    qdrant_url = os.getenv("QDRANT_URL")
    if qdrant_path is not None:
        client = QdrantClient(path=str(qdrant_path))
    elif qdrant_url:
        client = QdrantClient(url=qdrant_url, api_key=os.getenv("QDRANT_API_KEY"))
    else:
        client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
    model = SentenceTransformer(MODEL_NAME)
    reranker = load_reranker(reranker_model) if use_reranker else None

    chunk_count = 0
    try:
        info = client.get_collection(COLLECTION_NAME)
        chunk_count = int(info.points_count or 0)
    except Exception:
        chunk_count = 0

    latencies = []
    reciprocal_ranks = []
    hits_at_1 = 0
    hits_at_3 = 0
    hits_at_5 = 0
    keyword_hits = 0
    negative_abstained = 0
    negative_top_scores: list[float] = []
    factual_top_scores: list[float] = []
    observed_payloads: list[dict[str, Any]] = []
    try:
        scrolled, _ = client.scroll(
            collection_name=COLLECTION_NAME,
            limit=256,
            with_payload=True,
            with_vectors=False,
        )
        observed_payloads = [dict(p.payload or {}) for p in scrolled]
    except Exception:
        observed_payloads = []

    valid_queries_count = sum(1 for q in eval_items if not q["is_negative"])
    negative_queries_count = sum(1 for q in eval_items if q["is_negative"])

    print(
        f"[*] Executando {len(eval_items)} queries "
        f"({valid_queries_count} factuais + {negative_queries_count} fora de escopo)...\n"
    )

    try:
        fetch_limit = max(5, candidate_k) if reranker is not None else 5
        for idx, item in enumerate(eval_items, start=1):
            query = item["query"]
            expected_sources: list[str] = item["expected_sources"]
            expected_kws: list[str] = item["expected_keywords"]
            category = item["category"]
            is_negative = item["is_negative"]

            t0 = time.perf_counter()
            query_vector = model.encode(query, normalize_embeddings=True).tolist()

            try:
                response = client.query_points(
                    collection_name=COLLECTION_NAME,
                    query=query_vector,
                    limit=fetch_limit,
                    with_payload=True,
                )
                raw_points = response.points
            except AttributeError:
                raw_points = client.search(
                    collection_name=COLLECTION_NAME,
                    query_vector=query_vector,
                    limit=fetch_limit,
                    with_payload=True,
                )

            hits = [
                SearchHit(
                    score=float(p.score),
                    source=str((p.payload or {}).get("source", "")),
                    text=str((p.payload or {}).get("text", "")),
                    task_type=(p.payload or {}).get("task_type"),
                    chunk_index=(p.payload or {}).get(
                        "chunk_index", (p.payload or {}).get("chunk_id")
                    ),
                    source_id=(p.payload or {}).get("source_id"),
                    title=(p.payload or {}).get("title"),
                    page_or_time=(p.payload or {}).get("page_or_time"),
                    corpus_scope=(p.payload or {}).get("corpus_scope"),
                    ingestion_version=(p.payload or {}).get("ingestion_version"),
                )
                for p in raw_points
            ]
            if reranker is not None and hits:
                hits = rerank_hits(
                    query,
                    hits,
                    reranker,
                    top_k=5,
                    alpha=fusion_alpha,
                )
            else:
                hits = hits[:5]

            elapsed_ms = (time.perf_counter() - t0) * 1000
            latencies.append(elapsed_ms)

            top_score = hits[0].score if hits else 0.0
            if not observed_payloads and raw_points:
                observed_payloads.extend(dict(p.payload or {}) for p in raw_points)

            if is_negative:
                negative_top_scores.append(float(top_score))
                status = (
                    "ABSTENÇÃO CORRETA"
                    if top_score < effective_threshold
                    else "ALERTA: SCORE ELEVADO"
                )
                if top_score < effective_threshold:
                    negative_abstained += 1
                top1_source = Path(hits[0].source).name if hits else "Nenhum"
                print(f"[{idx}] {category}")
                print(f"    Query: '{query}'")
                print(
                    f"    Top Score: {top_score:.4f} | Status: {status} | Latência: {elapsed_ms:.1f}ms"
                )
                print(f"    Top-1 Recuperado: {top1_source}\n")
                continue

            factual_top_scores.append(float(top_score))
            found_rank = None
            retrieved_summary = []
            found_relevant_keyword = False

            for rank, hit in enumerate(hits, start=1):
                src = Path(hit.source).name
                chunk_idx = hit.chunk_index if hit.chunk_index is not None else "?"
                score = hit.score
                text = hit.text

                retrieved_summary.append(f"#{rank} {src}[c{chunk_idx}] ({score:.3f})")

                if (
                    any(exp.lower() in src.lower() for exp in expected_sources)
                    and found_rank is None
                ):
                    found_rank = rank
                    if rank <= 3 and (
                        not expected_kws
                        or any(kw.lower() in text.lower() for kw in expected_kws)
                    ):
                        found_relevant_keyword = True

            rr = 1.0 / found_rank if found_rank else 0.0
            reciprocal_ranks.append(rr)

            if found_rank == 1:
                hits_at_1 += 1
            if found_rank and found_rank <= 3:
                hits_at_3 += 1
            if found_rank and found_rank <= 5:
                hits_at_5 += 1
            if found_relevant_keyword:
                keyword_hits += 1

            status = f"HIT (Rank #{found_rank})" if found_rank else "MISS"
            print(f"[{idx}] {category}")
            print(f"    Query: '{query}'")
            print(
                f"    Esperado: {', '.join(expected_sources)} | "
                f"Status: {status} | Latência: {elapsed_ms:.1f}ms"
            )
            print(f"    Top-5: {', '.join(retrieved_summary)}")
            match_flag = "SIM" if found_relevant_keyword else "NÃO"
            print(f"    Termo Chave no Chunk Correto (Top-3): {match_flag}\n")
    finally:
        client.close()

    mrr = sum(reciprocal_ranks) / valid_queries_count
    hit_rate_1 = (hits_at_1 / valid_queries_count) * 100
    hit_rate_3 = (hits_at_3 / valid_queries_count) * 100
    hit_rate_5 = (hits_at_5 / valid_queries_count) * 100
    keyword_match_rate = (keyword_hits / valid_queries_count) * 100
    avg_latency = sum(latencies) / len(eval_items)
    min_factual_score = (
        round(min(factual_top_scores), 4) if factual_top_scores else None
    )
    max_neg_score = round(max(negative_top_scores), 4) if negative_top_scores else None

    print("=" * 75)
    print("   RESULTADOS CONSOLIDADOS DO BENCHMARK (HOMOLOGAÇÃO + ROBUSTEZ)")
    print("=" * 75)
    print(f"   • Total de Queries Factuais:                  {valid_queries_count}")
    print(
        f"   • Hit Rate @ 1:                               "
        f"{hit_rate_1:.1f}% ({hits_at_1}/{valid_queries_count})"
    )
    print(
        f"   • Hit Rate @ 3 (Top-K padrão):                "
        f"{hit_rate_3:.1f}% ({hits_at_3}/{valid_queries_count})"
    )
    print(
        f"   • Hit Rate @ 5:                               "
        f"{hit_rate_5:.1f}% ({hits_at_5}/{valid_queries_count})"
    )
    print(
        f"   • Taxa de Match de Termos Chave no Top-3:     "
        f"{keyword_match_rate:.1f}% ({keyword_hits}/{valid_queries_count})"
    )
    print(f"   • MRR (Mean Reciprocal Rank):                 {mrr:.4f}")
    print(
        f"   • Queries Negativas (Abstenção):              "
        f"{negative_abstained}/{negative_queries_count} (top_score={max_neg_score})"
    )
    print(f"   • Menor Top-Score Factual:                    {min_factual_score}")
    print(f"   • Latência Média Geral de Retrieval:          {avg_latency:.1f} ms")
    print("=" * 75)

    mlflow_params = build_mlflow_eval_params(
        observed_payloads,
        embedding_model=MODEL_NAME,
        collection=COLLECTION_NAME,
        top_k=3,
        threshold=effective_threshold,
        reranker=reranker_label,
        candidate_k=candidate_k if use_reranker else None,
        fusion_alpha=fusion_alpha if use_reranker else None,
        dataset=dataset,
    )

    summary_payload: dict[str, Any] = {
        "dataset": dataset,
        "total_factual_queries": valid_queries_count,
        "hit_rate_at_1": hit_rate_1,
        "hit_rate_at_3": hit_rate_3,
        "hit_rate_at_5": hit_rate_5,
        "keyword_match_rate_at_3": keyword_match_rate,
        "mrr": round(mrr, 4),
        "negative_cases_tested": negative_queries_count,
        "negative_abstained": negative_abstained,
        "negative_top_score": max_neg_score,
        "min_factual_top_score": min_factual_score,
        "threshold": effective_threshold,
        "reranker": reranker_label,
        "candidate_k": candidate_k if use_reranker else 3,
        "fusion_alpha": fusion_alpha if use_reranker else 0.0,
        "avg_latency_ms": round(avg_latency, 2),
        "chunk_count": chunk_count,
        "ingestion_version": mlflow_params["ingestion_version"],
        "collection": COLLECTION_NAME,
        "model": MODEL_NAME,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(summary_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[✓] Relatório consolidado exportado: {output_path}")

    logged = get_default_tracker().log_retrieval_evaluation(
        metrics={
            "hit_rate_at_1": hit_rate_1,
            "hit_rate_at_3": hit_rate_3,
            "hit_rate_at_5": hit_rate_5,
            "keyword_match_rate_at_3": keyword_match_rate,
            "mrr": round(mrr, 4),
            "avg_latency_ms": round(avg_latency, 2),
            "chunk_count": chunk_count,
            "negative_abstained": negative_abstained,
            "negative_cases_tested": negative_queries_count,
            "negative_top_score": max_neg_score,
            "min_factual_top_score": min_factual_score,
        },
        params=mlflow_params,
        run_name=run_name
        or (
            f"retrieval-{dataset}-reranked"
            if use_reranker
            else f"retrieval-{dataset}-baseline"
        ),
    )
    if logged:
        print("[✓] Métricas registradas no MLflow.\n")
    else:
        print("[i] MLflow indisponível ou desabilitado (no-op seguro).\n")
    return summary_payload


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark formal de retrieval do Vezo (baseline vs. reranker)."
    )
    parser.add_argument(
        "--dataset",
        choices=["sprint2", "golden_set"],
        default="sprint2",
        help="Conjunto de consultas avaliado.",
    )
    parser.add_argument(
        "--reranker",
        action="store_true",
        help="Ativa busca em 2 etapas (Qdrant Top-10 -> Cross-Encoder -> Top-3).",
    )
    parser.add_argument(
        "--reranker-model",
        default=DEFAULT_RERANKER_MODEL,
        help="Modelo Cross-Encoder utilizado quando --reranker estiver ativo.",
    )
    parser.add_argument(
        "--candidate-k",
        type=int,
        default=DEFAULT_RERANKER_CANDIDATES,
        help="Candidatos recuperados no Estágio 1 (Qdrant).",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=DEFAULT_RERANKER_ALPHA,
        help="Peso alpha da fusão convexa entre Cross-Encoder e bi-encoder.",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Limiar explícito do guardrail (padrão: 0.50 baseline / 0.24 reranker).",
    )
    parser.add_argument(
        "--qdrant-path",
        type=Path,
        default=None,
        help="Caminho local do Qdrant em disco (opcional; sobrepõe host/porta).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/evaluation_summary.json"),
        help="Arquivo JSON de saída do resumo consolidado.",
    )
    args = parser.parse_args(argv)
    run_evaluation(
        use_reranker=args.reranker,
        reranker_model=args.reranker_model,
        candidate_k=args.candidate_k,
        fusion_alpha=args.alpha,
        threshold=args.threshold,
        dataset=args.dataset,
        qdrant_path=args.qdrant_path,
        output_path=args.output,
    )


if __name__ == "__main__":
    main()
