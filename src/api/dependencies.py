"""Dependências de sessão segura e provedor de orquestrador multiagentes da API."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, status

from src.agents.analysis_planning_agent import AnalysisPlanningAgent
from src.agents.llm import CallPacer, GroqLLM, LLMConfig, load_api_key
from src.agents.orchestrator import MultiAgentOrchestrator
from src.agents.research_agent import QdrantRetriever, ResearchAgent
from src.agents.validation_agent import ValidationAgent

from .storage import SessionRecord, VezoStore, hash_session_token

SESSION_COOKIE_NAME = "vezo_session"


class ServiceUnavailableError(RuntimeError):
    """Indisponibilidade temporária do Qdrant ou provedor LLM (sem inventar resposta)."""


OrchestratorProvider = Callable[[], MultiAgentOrchestrator]


def get_store(request: Request) -> VezoStore:
    store: VezoStore = request.app.state.store
    return store


def extract_session_token(
    vezo_session: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
    x_session_token: Annotated[str | None, Header(alias="X-Session-Token")] = None,
) -> str | None:
    """Extrai o token opaco atual do cookie HttpOnly ou fallback X-Session-Token."""
    return vezo_session or x_session_token


def require_session_token(
    raw_token: Annotated[str | None, Depends(extract_session_token)],
) -> str:
    """Exige presença do token opaco atual (para logout e gestão de dispositivos)."""
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão ausente. Crie uma sessão em POST /sessions.",
        )
    return raw_token


def require_authenticated_session(
    request: Request,
    raw_token: Annotated[str | None, Depends(extract_session_token)],
) -> SessionRecord:
    """Autentica a sessão por cookie HttpOnly ou fallback opcional X-Session-Token."""
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão ausente. Crie uma sessão em POST /sessions.",
        )
    store = get_store(request)
    session = store.get_session_by_token(raw_token)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de sessão inválido ou expirado.",
        )
    now_provider = getattr(request.app.state, "now_provider", None)
    current_now = now_provider() if callable(now_provider) else None
    store.touch_session_token_if_stale(
        hash_session_token(raw_token),
        now=current_now,
    )
    return session


def require_session(
    session: Annotated[SessionRecord, Depends(require_authenticated_session)],
) -> SessionRecord:
    """Exige sessão autenticada com consentimento LGPD ativo."""
    if not session.preferences.consent_accepted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Consentimento LGPD ausente ou revogado. "
                "Aceite o termo de privacidade para usar o Vezo."
            ),
        )
    return session


StoreDep = Annotated[VezoStore, Depends(get_store)]
CurrentTokenDep = Annotated[str, Depends(require_session_token)]
AuthenticatedSessionDep = Annotated[
    SessionRecord, Depends(require_authenticated_session)
]
SessionDep = Annotated[SessionRecord, Depends(require_session)]


class DefaultOrchestratorManager:
    """Inicialização tardia e segura de QdrantRetriever + GroqLLM para /chat/query.

    Mantém um `CallPacer` compartilhado entre requisições HTTP para respeitar o
    intervalo mínimo entre chamadas à Groq (evitando estouros HTTP 429 em sequência).
    """

    def __init__(self, pacer: CallPacer | None = None) -> None:
        self._pacer = pacer or CallPacer()

    def get_llm(self, *, max_tokens: int = 2048) -> GroqLLM:
        env_path = Path(".env")
        if not os.getenv("GROQ_API_KEY") and env_path.is_file():
            load_api_key(env_path)

        if not os.getenv("GROQ_API_KEY"):
            raise ServiceUnavailableError(
                "Provedor LLM indisponível (GROQ_API_KEY não configurada). "
                "Nenhuma resposta foi inventada."
            )

        min_interval = max(0.0, float(os.getenv("VEZO_LLM_MIN_CALL_INTERVAL", "1.5")))
        llm = GroqLLM(LLMConfig(max_tokens=max_tokens, min_call_interval=min_interval))
        if hasattr(llm, "set_pacer"):
            llm.set_pacer(self._pacer)
        return llm

    def get(
        self, scope: str = "demo", user_id: str | None = None
    ) -> MultiAgentOrchestrator:
        llm = self.get_llm()

        try:
            retriever = QdrantRetriever(
                collection="vezo_user_private" if scope == "private" else None,
                user_id=user_id if scope == "private" else None,
            )
        except Exception as exc:
            raise ServiceUnavailableError(
                "Base vetorial Qdrant indisponível no momento. "
                "Nenhuma resposta foi inventada."
            ) from exc

        threshold = getattr(retriever, "recommended_threshold", 0.50)
        reranker_tag = (
            getattr(retriever, "reranker_model", "cross-encoder")
            if getattr(retriever, "reranker_enabled", False)
            else "none"
        )
        orchestrator = MultiAgentOrchestrator(
            ResearchAgent(retriever, llm, threshold=threshold),
            AnalysisPlanningAgent(llm),
            ValidationAgent(llm),
            llm,
            mode="live",
            config={
                "source": "fastapi",
                "threshold": threshold,
                "reranker": reranker_tag,
            },
        )
        return orchestrator

    def close(self) -> None:
        """Os clientes são fechados ao final de cada consulta."""
