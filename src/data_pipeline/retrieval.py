"""Consulta à base vetorial populada pela ingestão (TASK-03).

Lê a mesma collection, o mesmo modelo de embeddings e o mesmo formato de
payload gravados por src/data_pipeline/ingestion.py:
    payload = {"text", "source", "task_type", "user_id", "created_at", "chunk_index"}

Configuração por variáveis de ambiente:
    QDRANT_URL         URL do servidor Qdrant (ex.: http://localhost:6333, TASK-02).
                       Se ausente, usa o modo local em QDRANT_PATH, como a ingestão.
    QDRANT_API_KEY     Chave do servidor, se houver.
    QDRANT_PATH        Pasta do modo local (padrão: data/qdrant).
    QDRANT_COLLECTION  Nome da collection (padrão: rotina_estudante_multimodal).
"""

from __future__ import annotations

import atexit
import os
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

if TYPE_CHECKING:
    from qdrant_client import QdrantClient

    from .reranker import CrossEncoderLike

PROJECT_ROOT = Path(__file__).resolve().parents[2]


EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_COLLECTION = os.getenv("QDRANT_COLLECTION", "rotina_estudante_multimodal")
DEFAULT_LOCAL_PATH = Path(os.getenv("QDRANT_PATH", PROJECT_ROOT / "data" / "qdrant"))


class Embedder(Protocol):
    def encode(self, sentences: Any, /, **kwargs: Any) -> Any: ...


@dataclass(frozen=True)
class SearchHit:
    score: float
    source: str
    text: str
    task_type: str | None
    chunk_index: int | None
    source_id: str | None = None
    title: str | None = None
    page_or_time: str | None = None
    corpus_scope: str | None = None
    ingestion_version: str | None = None


def _normalize(text: str) -> str:
    # OCR e PDF quebram linhas no meio de frases: compara ignorando espaços e caixa.
    return " ".join(text.split()).casefold()


def expected_rank(
    hits: list[SearchHit],
    expected_source: str | None = None,
    expected_text: str | None = None,
) -> int | None:
    """Posição (1-based) do primeiro trecho cuja fonte contém expected_source e
    cujo texto contém expected_text, ou None se nenhum dos hits atende."""
    for rank, hit in enumerate(hits, start=1):
        source_ok = expected_source is None or _normalize(
            expected_source
        ) in _normalize(hit.source)
        text_ok = expected_text is None or _normalize(expected_text) in _normalize(
            hit.text
        )
        if source_ok and text_ok:
            return rank
    return None


class _SharedLocalQdrantClient:
    """Proxy thread-safe sobre um QdrantClient local em disco compartilhado no processo.

    No modo disco (`QdrantClient(path=...)`), o Qdrant usa lock exclusivo de arquivo.
    Compartilhar uma única instância por caminho + serializar operações com RLock evita
    erros 503 intermitentes sob requisições concorrentes (ex.: troca rápida de abas ou
    double-mount do React) sem fechar o cliente compartilhado a cada chamada.
    """

    def __init__(self, inner: QdrantClient) -> None:
        self._inner = inner
        self._lock = threading.RLock()

    def close(self, *args: Any, **kwargs: Any) -> None:
        # No-op: o cliente compartilhado permanece aberto até o encerramento do processo.
        return None

    def _force_close(self) -> None:
        with self._lock:
            self._inner.close()

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def _locked(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                return attr(*args, **kwargs)

        return _locked


_LOCAL_POOL_LOCK = threading.RLock()
_LOCAL_CLIENTS: dict[Path, _SharedLocalQdrantClient] = {}


def close_local_clients() -> None:
    """Fecha todos os clientes locais em cache (usado no shutdown do processo/testes)."""
    with _LOCAL_POOL_LOCK:
        clients = list(_LOCAL_CLIENTS.values())
        _LOCAL_CLIENTS.clear()
    for shared in clients:
        try:
            shared._force_close()
        except Exception:
            pass


atexit.register(close_local_clients)


def get_client(
    local_path: Path | str | None = None, *, create_if_missing: bool = False
) -> QdrantClient:
    """Servidor se QDRANT_URL estiver definido; senão, o Qdrant local em disco.

    No modo local, reutiliza um proxy thread-safe por diretório resolvido para evitar
    conflitos de lock de pasta entre threads concorrentes no mesmo processo.
    """
    from qdrant_client import QdrantClient

    url = os.getenv("QDRANT_URL")
    if url:
        return QdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY"))
    path = Path(local_path or DEFAULT_LOCAL_PATH)
    if not path.is_dir():
        if not create_if_missing:
            raise FileNotFoundError(f"Base vetorial local não encontrada em {path}.")
        path.mkdir(parents=True, exist_ok=True)
    resolved = path.resolve()
    with _LOCAL_POOL_LOCK:
        shared = _LOCAL_CLIENTS.get(resolved)
        if shared is None:
            shared = _SharedLocalQdrantClient(QdrantClient(path=str(resolved)))
            _LOCAL_CLIENTS[resolved] = shared
        return cast("QdrantClient", shared)


@lru_cache(maxsize=1)
def load_embedder(model_name: str = EMBEDDING_MODEL) -> Embedder:
    from sentence_transformers import SentenceTransformer

    return cast(Embedder, SentenceTransformer(model_name, device="cpu"))


def search(
    client: QdrantClient,
    model: Embedder,
    query: str,
    top_k: int = 3,
    collection: str = DEFAULT_COLLECTION,
    user_id: str | None = None,
    *,
    source: str | None = None,
    reranker: CrossEncoderLike | None = None,
    candidate_k: int = 10,
    fusion_alpha: float = 0.50,
) -> list[SearchHit]:
    """Busca os top_k trechos mais próximos da pergunta.

    A collection usa distância cosseno, então o score fica em [-1, 1]
    (maior = mais próximo), com ou sem normalização do vetor. Quando
    `reranker` é fornecido, executa busca em 2 etapas (Qdrant `candidate_k`
    -> Cross-Encoder + fusão convexa -> `top_k`).
    """
    vector = model.encode([query], normalize_embeddings=True, show_progress_bar=False)[
        0
    ]
    from qdrant_client import models

    must_conditions: list[Any] = []
    if user_id is not None:
        must_conditions.extend(
            [
                models.FieldCondition(
                    key="user_id", match=models.MatchValue(value=user_id)
                ),
                models.FieldCondition(
                    key="corpus_scope", match=models.MatchValue(value="private")
                ),
            ]
        )
    if source is not None:
        must_conditions.append(
            models.FieldCondition(key="source", match=models.MatchValue(value=source))
        )
    query_filter = models.Filter(must=must_conditions) if must_conditions else None
    fetch_limit = max(top_k, candidate_k) if reranker is not None else top_k
    response = client.query_points(
        collection_name=collection,
        query=[float(x) for x in vector],
        query_filter=query_filter,
        limit=fetch_limit,
        with_payload=True,
    )
    hits = []
    for point in response.points:
        payload = point.payload or {}
        hits.append(
            SearchHit(
                score=float(point.score),
                source=str(payload.get("source", "?")),
                text=str(payload.get("text", "")),
                task_type=payload.get("task_type"),
                chunk_index=payload.get("chunk_index"),
                source_id=payload.get("source_id"),
                title=payload.get("title"),
                page_or_time=payload.get("page_or_time"),
                corpus_scope=payload.get("corpus_scope"),
                ingestion_version=payload.get("ingestion_version"),
            )
        )
    if reranker is not None and hits:
        from .reranker import rerank_hits

        return rerank_hits(
            query,
            hits,
            reranker,
            top_k=top_k,
            alpha=fusion_alpha,
        )
    return hits
