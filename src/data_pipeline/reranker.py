"""Reranking em 2 etapas (Qdrant Top-10 -> Cross-Encoder -> Top-3) — TASK-F3-15 (#84).

Responsabilidades:
- Reordenar candidatos recuperados pelo bi-encoder (`paraphrase-multilingual-MiniLM-L12-v2`)
  usando um Cross-Encoder multilíngue (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`).
- Combinar probabilidade sigmoide do Cross-Encoder com a similaridade de cosseno do
  bi-encoder via fusão convexa (`alpha * sigmoid(logit) + (1 - alpha) * cosine`),
  preservando a faixa `[0, 1]` compatível com `EvidenceChunk.score` (`[-1, 1]`) e
  garantindo separação limpa entre consultas factuais e fora de domínio (`GS-12`).
- Permanecer desabilitado por padrão (`VEZO_ENABLE_RERANKER=false`) para não aumentar
  consumo de RAM em deploys enxutos nem exigir download de modelo em testes leves.
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from dataclasses import replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Protocol, cast

if TYPE_CHECKING:
    from .retrieval import SearchHit

DEFAULT_RERANKER_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
DEFAULT_RERANKER_CANDIDATES = 10
DEFAULT_RERANKER_ALPHA = 0.50

# Limiares oficiais do guardrail pré-LLM (0 chamadas LLM quando top_score < threshold):
# - Bi-encoder puro: 0.50 (GS-12 = 0.4297 < 0.50 < 0.5256 = menor factual)
# - 2 etapas + fusão (alpha=0.50): 0.24 (GS-12 = 0.2166 < 0.24 < 0.2667 = menor factual)
BIENCODER_GUARDRAIL_THRESHOLD = 0.50
RERANKER_GUARDRAIL_THRESHOLD = 0.24


class CrossEncoderLike(Protocol):
    """Interface mínima de um Cross-Encoder (real ou double determinístico offline)."""

    def predict(
        self, sentences: list[tuple[str, str]], /, **kwargs: Any
    ) -> Sequence[Any]: ...


def sigmoid(logit: float) -> float:
    """Converte logit finito do Cross-Encoder em probabilidade em (0, 1) sem overflow."""
    value = float(logit)
    if not math.isfinite(value):
        raise ValueError("Logit do reranker deve ser finito.")
    if value >= 0.0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def is_reranker_enabled() -> bool:
    """Retorna True somente quando `VEZO_ENABLE_RERANKER` estiver explicitamente ativo."""
    raw = os.getenv("VEZO_ENABLE_RERANKER", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def get_reranker_model_name() -> str:
    """Nome do modelo Cross-Encoder configurado por ambiente ou padrão oficial."""
    raw = os.getenv("VEZO_RERANKER_MODEL", "").strip()
    return raw or DEFAULT_RERANKER_MODEL


def get_reranker_candidates() -> int:
    """Quantidade de candidatos buscados no Estágio 1 (Qdrant) antes do reranking."""
    raw = os.getenv("VEZO_RERANKER_CANDIDATES", "").strip()
    if not raw:
        return DEFAULT_RERANKER_CANDIDATES
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_RERANKER_CANDIDATES
    return max(3, min(parsed, 50))


def get_reranker_alpha() -> float:
    """Peso `alpha` da fusão convexa entre Cross-Encoder e cosseno do bi-encoder."""
    raw = os.getenv("VEZO_RERANKER_ALPHA", "").strip()
    if not raw:
        return DEFAULT_RERANKER_ALPHA
    try:
        parsed = float(raw)
    except ValueError:
        return DEFAULT_RERANKER_ALPHA
    if not math.isfinite(parsed) or not 0.0 <= parsed <= 1.0:
        return DEFAULT_RERANKER_ALPHA
    return parsed


def resolve_guardrail_threshold(*, reranker_enabled: bool) -> float:
    """Resolve o limiar do guardrail pré-LLM conforme o estágio de retrieval ativo."""
    if not reranker_enabled:
        return BIENCODER_GUARDRAIL_THRESHOLD
    raw = os.getenv("VEZO_RERANKER_THRESHOLD", "").strip()
    if not raw:
        return RERANKER_GUARDRAIL_THRESHOLD
    try:
        parsed = float(raw)
    except ValueError:
        return RERANKER_GUARDRAIL_THRESHOLD
    if not math.isfinite(parsed) or not 0.0 <= parsed <= 1.0:
        return RERANKER_GUARDRAIL_THRESHOLD
    return parsed


@lru_cache(maxsize=1)
def load_reranker(model_name: str = DEFAULT_RERANKER_MODEL) -> CrossEncoderLike:
    """Carrega o Cross-Encoder em CPU com cache de processo (import tardio)."""
    from sentence_transformers import CrossEncoder

    return cast(CrossEncoderLike, CrossEncoder(model_name, device="cpu"))


def rerank_hits(
    query: str,
    hits: Sequence[SearchHit],
    reranker: CrossEncoderLike,
    *,
    top_k: int = 3,
    alpha: float = DEFAULT_RERANKER_ALPHA,
) -> list[SearchHit]:
    """Reordena candidatos do Estágio 1 usando Cross-Encoder + fusão convexa."""
    if top_k < 1:
        raise ValueError("top_k deve ser >= 1.")
    if not math.isfinite(alpha) or not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha deve estar em [0.0, 1.0].")
    if not hits:
        return []

    pairs = [(query, hit.text) for hit in hits]
    try:
        raw_logits = reranker.predict(pairs, show_progress_bar=False)
    except TypeError:
        # Doubles simples em testes podem aceitar apenas o argumento posicional `pairs`.
        raw_logits = reranker.predict(pairs)

    logits_list = [float(val) for val in raw_logits]
    if len(logits_list) != len(hits):
        raise ValueError(
            "Quantidade de scores do reranker diverge da quantidade de candidatos."
        )

    rescored: list[SearchHit] = []
    for hit, logit in zip(hits, logits_list, strict=True):
        ce_prob = sigmoid(logit)
        bi_score = max(0.0, min(1.0, float(hit.score)))
        fused = (alpha * ce_prob) + ((1.0 - alpha) * bi_score)
        rescored.append(replace(hit, score=float(fused)))

    rescored.sort(key=lambda item: item.score, reverse=True)
    return rescored[:top_k]
