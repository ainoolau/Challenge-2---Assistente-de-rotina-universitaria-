"""Pesquisa: recuperação existente, gate pré-LLM e extração com citações."""

import re
from dataclasses import replace
from pathlib import PureWindowsPath
from typing import Any, Protocol, cast

from .llm import StructuredLLM
from .schemas import EvidenceChunk, ResearchNotes, RetrievalResult

# Detecta consultas explícitas sobre a agenda/rotina pessoal do usuário no escopo privado.
# Nunca casa perguntas factuais externas (ex.: GS-12 sobre nota de corte).
_PERSONAL_SCHEDULE_QUERY_RE = re.compile(
    r"(?i)(?:"
    r"\bminha\s+(?:agenda|rotina|pr[oó]xima)\b"
    r"|\bmeus?\s+(?:compromissos?|hor[aá]rios?|aulas?|metas?|estudos?|eventos?|prazos?)\b"
    r"|\bpr[oó]xim[ao]s?\s+(?:aula|compromisso|evento|prova|entrega|reuni[aã]o|plant[aã]o|atividade)\b"
    r"|\b(?:o\s+que|quais?)\s+(?:eu\s+)?tenho\s+(?:hoje|amanh[ãa]|nessa|nesta|na\s+semana|agora|depois)\b"
    r"|\b(?:hor[aá]rio\s+de\s+sono|sono\s+protegido)\b"
    r")"
)


_SLEEP_OR_PREFS_QUERY_RE = re.compile(r"(?i)\b(?:sono|dormir|acordar|fuso|timezone)\b")


def is_personal_schedule_query(question: str) -> bool:
    """Retorna True se a pergunta consulta diretamente a agenda/rotina pessoal da sessão."""
    return bool(_PERSONAL_SCHEDULE_QUERY_RE.search(question or ""))


def _is_mirror_header_only(text: str) -> bool:
    """Identifica o chunk de cabeçalho/preferências do espelho sem compromissos ou metas."""
    has_header = "# Minha Agenda e Rotina no Vezo" in text or "Sono protegido:" in text
    has_schedule_body = any(
        marker in text
        for marker in (
            "### ",
            "## Próximos",
            "## Rotina",
            "## Metas",
            "## Histórico",
            "## Compromissos",
        )
    )
    return has_header and not has_schedule_body


def normalize(text):
    return " ".join(text.split()).casefold()


class Retriever(Protocol):
    def retrieve(self, question: str) -> list[EvidenceChunk]: ...


class QdrantRetriever:
    def __init__(
        self,
        local_path=None,
        collection=None,
        user_id=None,
        *,
        use_reranker=None,
        reranker=None,
        reranker_model=None,
        candidate_k=None,
        fusion_alpha=None,
    ):
        # Imports tardios: testes simulados não abrem banco nem carregam modelos.
        from qdrant_client.models import Distance

        from src.data_pipeline.reranker import (
            get_reranker_alpha,
            get_reranker_candidates,
            get_reranker_model_name,
            is_reranker_enabled,
            load_reranker,
            resolve_guardrail_threshold,
        )
        from src.data_pipeline.retrieval import (
            DEFAULT_COLLECTION,
            get_client,
            load_embedder,
        )

        self.collection = collection or DEFAULT_COLLECTION
        self.user_id = user_id
        self.reranker = reranker
        self.reranker_model = reranker_model or get_reranker_model_name()
        self.candidate_k = (
            int(candidate_k) if candidate_k is not None else get_reranker_candidates()
        )
        self.fusion_alpha = (
            float(fusion_alpha) if fusion_alpha is not None else get_reranker_alpha()
        )
        self.reranker_enabled = (
            True
            if reranker is not None
            else (
                bool(use_reranker)
                if use_reranker is not None
                else is_reranker_enabled()
            )
        )
        self.recommended_threshold = resolve_guardrail_threshold(
            reranker_enabled=self.reranker_enabled
        )
        if self.collection == "vezo_user_private" and not user_id:
            raise ValueError("Sessão obrigatória para consulta privada")
        try:
            self.client = get_client(local_path)
        except FileNotFoundError:
            if self.collection != "vezo_user_private":
                raise
            self.client = None
            return
        try:
            if (
                self.collection == "vezo_user_private"
                and not self.client.collection_exists(self.collection)
            ):
                return
            info = self.client.get_collection(self.collection)
            vectors = info.config.params.vectors
            if (
                isinstance(vectors, dict)
                or vectors.distance != Distance.COSINE
                or vectors.size != 384
            ):
                raise ValueError(
                    "Coleção deve usar vetor único de 384 dimensões e distância COSINE"
                )
            self.model = load_embedder()
            if self.reranker_enabled and self.reranker is None:
                self.reranker = load_reranker(self.reranker_model)
        except Exception:
            self.client.close()
            raise

    def retrieve(self, question):
        from src.data_pipeline.retrieval import search

        if self.client is None or (
            self.collection == "vezo_user_private"
            and not self.client.collection_exists(self.collection)
        ):
            return []
        if not hasattr(self, "model"):
            from src.data_pipeline.retrieval import load_embedder

            self.model = load_embedder()
        if self.reranker_enabled and self.reranker is None:
            from src.data_pipeline.reranker import load_reranker

            self.reranker = load_reranker(self.reranker_model)
        hits = search(
            self.client,
            self.model,
            question,
            top_k=3,
            collection=self.collection,
            user_id=self.user_id,
            reranker=self.reranker if self.reranker_enabled else None,
            candidate_k=self.candidate_k,
            fusion_alpha=self.fusion_alpha,
        )
        # No escopo privado, garante acesso ao espelho vivo da agenda (`minha_agenda_vezo.txt`):
        # 1) Em perguntas explícitas sobre a própria agenda/rotina (ex.: "Qual é a minha próxima
        #    aula ou compromisso?"), consulta diretamente `minha_agenda_vezo.txt` via bi-encoder
        #    para evitar que o Cross-Encoder derrube o score abaixo do limiar por ausência do
        #    título literal do compromisso na pergunta.
        # 2) Nas demais perguntas em domínio (score >= threshold), preserva o espelho no Top-3
        #    caso um PDF extenso o tenha empurrado para fora — sem nunca enfraquecer o bloqueio
        #    pré-LLM para perguntas fora de domínio (GS-12).
        if self.collection == "vezo_user_private" and self.user_id:
            has_mirror = any(
                PureWindowsPath(h.source.replace("/", "\\")).name
                == "minha_agenda_vezo.txt"
                for h in hits
            )
            passed_gate = bool(hits) and (
                max(h.score for h in hits) >= self.recommended_threshold
            )
            if is_personal_schedule_query(question):
                mirror_hits = search(
                    self.client,
                    self.model,
                    question,
                    top_k=5,
                    collection=self.collection,
                    user_id=self.user_id,
                    source="minha_agenda_vezo.txt",
                    reranker=None,
                    candidate_k=5,
                    fusion_alpha=self.fusion_alpha,
                )
                if mirror_hits:
                    if len(mirror_hits) > 1 and not _SLEEP_OR_PREFS_QUERY_RE.search(
                        question or ""
                    ):
                        ordered_mirror = [
                            h for h in mirror_hits if not _is_mirror_header_only(h.text)
                        ] + [h for h in mirror_hits if _is_mirror_header_only(h.text)]
                    else:
                        ordered_mirror = list(mirror_hits)
                    promoted_mirror = [
                        replace(
                            hit,
                            score=max(hit.score, self.recommended_threshold),
                        )
                        if idx == 0 and hit.score < self.recommended_threshold
                        else hit
                        for idx, hit in enumerate(ordered_mirror)
                    ]
                    if passed_gate:
                        non_mirror = [
                            h
                            for h in hits
                            if PureWindowsPath(h.source.replace("/", "\\")).name
                            != "minha_agenda_vezo.txt"
                        ]
                        kept_non_mirror = non_mirror[:2]
                        mirror_slots = max(1, 3 - len(kept_non_mirror))
                        hits = [*kept_non_mirror, *promoted_mirror[:mirror_slots]]
                    else:
                        hits = promoted_mirror[:3]
            elif passed_gate and not has_mirror:
                mirror_hits = search(
                    self.client,
                    self.model,
                    question,
                    top_k=1,
                    collection=self.collection,
                    user_id=self.user_id,
                    source="minha_agenda_vezo.txt",
                    reranker=self.reranker if self.reranker_enabled else None,
                    candidate_k=3,
                    fusion_alpha=self.fusion_alpha,
                )
                min_mirror_score = 0.18 if self.reranker_enabled else 0.30
                if mirror_hits and mirror_hits[0].score >= min_mirror_score:
                    hits = [*hits[:2], mirror_hits[0]]
        return [
            EvidenceChunk(
                source_id=f"C{i}",
                source=PureWindowsPath(hit.source.replace("/", "\\")).name,
                text=hit.text,
                score=hit.score,
                chunk_index=hit.chunk_index,
                task_type=hit.task_type,
                title=hit.title,
                page_or_time=hit.page_or_time,
            )
            for i, hit in enumerate(hits, 1)
            if hit.text.strip()
        ]

    def close(self):
        if self.client is not None:
            self.client.close()


class ResearchAgent:
    def __init__(self, retriever: Retriever, llm: StructuredLLM, threshold=0.50):
        if not -1 <= threshold <= 1:
            raise ValueError("Limiar deve ser uma similaridade finita entre -1 e 1")
        self.retriever, self.llm, self.threshold = retriever, llm, threshold

    def execute(self, question, reference_time: str | None = None):
        # Busca complementar apenas quando a pergunta contém duas orações interrogativas.
        # Não usa gabarito e não chama LLM antes do gate.
        parts = re.split(
            r"\s+e\s+(?=(?:o que|qual|quais|como|quando|quanto)\b)",
            question,
            maxsplit=1,
            flags=re.IGNORECASE,
        )
        queries = list(
            dict.fromkeys([question, *parts] if len(parts) == 2 else [question])
        )
        batches = [
            sorted(self.retriever.retrieve(query), key=lambda c: c.score, reverse=True)[
                :3
            ]
            for query in queries
        ]
        candidates = [batch[0] for batch in batches[1:] if batch] + [
            c for batch in batches for c in batch
        ]
        chosen = []
        seen = set()
        for chunk in candidates:
            key = (chunk.source, chunk.chunk_index, chunk.text)
            if key not in seen:
                chosen.append(chunk)
                seen.add(key)
            if len(chosen) == (5 if len(queries) > 1 else 3):
                break
        chunks = [
            chunk.model_copy(update={"source_id": f"C{i}"})
            for i, chunk in enumerate(
                sorted(chosen, key=lambda c: c.score, reverse=True), 1
            )
        ]
        score = max((c.score for c in chunks), default=None)
        if score is None or score < self.threshold:
            return RetrievalResult(
                abstained=True,
                top_score=score,
                queries=queries,
                chunks=chunks,
                gaps=["Evidência abaixo do limiar pré-LLM"],
                needs_review=False,
            )
        rounds = []
        for research_attempt in range(2):
            research_payload: dict[str, Any] = {
                "question": question,
                "chunks": [
                    {
                        "source_id": c.source_id,
                        "source": c.source,
                        "text": c.text,
                    }
                    for c in chunks
                ],
                "refinement_available": research_attempt == 0,
            }
            if reference_time:
                research_payload["current_datetime"] = reference_time
            notes = cast(
                ResearchNotes,
                self.llm.complete(
                    "research",
                    "Extraia fatos relevantes à pergunta explicitamente presentes nos trechos. "
                    "Preserve fatos parciais mesmo quando outra parte da pergunta não foi encontrada. "
                    "Cada fato precisa de source_id e quote literal contínua, sem paráfrase dentro de quote. "
                    "Não misture perfis de estudantes nem atribua ao usuário o perfil de um documento. "
                    "Se `current_datetime` for informado e a pergunta tratar de 'hoje', 'amanhã' ou 'próxima' aula/evento, "
                    "priorize compromissos futuros em `minha_agenda_vezo.txt` e datas >= `current_datetime`, "
                    "nunca tratando datas já passadas como a próxima ocorrência. "
                    "Registre as lacunas documentais em gaps. Planejamento é calculado por outro componente. "
                    "Se uma informação documental essencial faltar, additional_queries deve conter pelo menos uma busca "
                    "curta específica para encontrá-la (máximo duas); reformule com sinônimos e termos do domínio, sem inventar valores. "
                    "facts vazio somente se nenhum trecho contiver qualquer fato útil à pergunta.",
                    research_payload,
                    ResearchNotes,
                ),
            )
            rounds.append(
                {
                    "chunks": [c.model_dump() for c in chunks],
                    "notes": notes.model_dump(),
                }
            )
            additions = [
                q
                for q in notes.additional_queries
                if q.strip() and q not in queries and len(q) <= 500
            ]
            if research_attempt or not notes.gaps or not additions:
                break
            extra = [
                sorted(self.retriever.retrieve(q), key=lambda c: c.score, reverse=True)[
                    :3
                ]
                for q in additions
            ]
            queries.extend(additions)
            fact_ids = {f.source_id for f in notes.facts}
            candidates = [c for c in chunks if c.source_id in fact_ids] or chunks[:1]
            candidates += (
                [batch[0] for batch in extra if batch]
                + [c for batch in extra for c in batch]
                + chunks
            )
            chosen, seen = [], set()
            for chunk in candidates:
                key = (chunk.source, chunk.chunk_index, chunk.text)
                if key not in seen:
                    chosen.append(chunk)
                    seen.add(key)
                if len(chosen) == (5 if len(queries) > 1 else 3):
                    break
            chunks = [
                chunk.model_copy(update={"source_id": f"C{i}"})
                for i, chunk in enumerate(
                    sorted(chosen, key=lambda c: c.score, reverse=True), 1
                )
            ]
        score = max((c.score for c in chunks), default=None)
        by_id = {c.source_id: c for c in chunks}
        facts = [
            f
            for f in notes.facts
            if f.source_id in by_id
            and normalize(f.quote) in normalize(by_id[f.source_id].text)
        ]
        gaps = list(notes.gaps)
        if len(facts) != len(notes.facts):
            gaps.append("Extrações sem citação literal válida foram descartadas")
        return RetrievalResult(
            rounds=rounds,
            abstained=not facts,
            top_score=score,
            queries=queries,
            chunks=chunks,
            citations=list(dict.fromkeys(f.source_id for f in facts)),
            verified_facts=facts,
            gaps=gaps,
            needs_review=True,
        )
