"""Aplicação FastAPI do Vezo: sessões persistentes, CRUD /schedule, planejamento e chat."""

from __future__ import annotations

import math
import os
import tempfile
import urllib.request
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, cast
from zoneinfo import ZoneInfo

from fastapi import (
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from src.agents.schemas import AgentRequest
from src.core.planning import (
    audit_plan,
    audit_rebalance,
    detect_input_conflicts,
    expand_sleep_slots,
    free_windows,
    overlaps,
    plan,
    rebalance,
)
from src.core.schemas import (
    Interval,
    PlanningProposal,
    PlanningRequest,
    ProposedBlock,
    RebalanceProposal,
    RebalanceRequest,
    ScheduleSlot,
    StudyGoal,
)

from .dependencies import (
    SESSION_COOKIE_NAME,
    DefaultOrchestratorManager,
    OrchestratorProvider,
    ServiceUnavailableError,
    SessionDep,
    StoreDep,
)
from .schemas import (
    ChatHistoryMessage,
    ChatQueryRequest,
    ChatQueryResponse,
    CitationItem,
    DocumentItem,
    DocumentUploadResponse,
    HealthResponse,
    OptimizeScheduleRequest,
    PreferencesUpdateRequest,
    ProposalActionResponse,
    ReallocateScheduleRequest,
    ScheduleItemCreate,
    ScheduleItemResponse,
    ScheduleItemUpdate,
    ScheduleListResponse,
    ScheduleProposalResponse,
    SessionCreateRequest,
    SessionPreferences,
    SessionResponse,
)
from .storage import (
    ProposalStateError,
    VersionConflictError,
    VezoStore,
)


def _probe_qdrant_health(timeout: float = 2.0) -> tuple[bool, bool]:
    """Verifica acesso autenticado da API ao Qdrant via `GET /collections` (sem vazar segredos)."""
    qdrant_url = os.getenv("QDRANT_URL", "").strip()
    if qdrant_url:
        headers = {"User-Agent": "vezo-api-health/1.0"}
        api_key = os.getenv("QDRANT_API_KEY", "").strip()
        if api_key:
            headers["api-key"] = api_key
        # Usa leitura autenticada (`/collections`) em vez de `/readyz`, pois endpoints
        # de saúde do Qdrant respondem 200 mesmo com chave inválida ou sem permissão.
        req = urllib.request.Request(
            f"{qdrant_url.rstrip('/')}/collections",
            headers=headers,
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return True, 200 <= int(resp.status) < 300
        except Exception:
            return True, False
    if Path("data/qdrant").is_dir():
        return True, True
    return False, False


def _validation_error_detail(exc: ValidationError) -> list[dict[str, Any]]:
    """Serializa erros Pydantic de forma segura para JSON (evita HTTP 500 em 422)."""
    return [dict(err) for err in exc.errors(include_input=False, include_context=False)]


def _ceil_to_minutes(dt: datetime, step_minutes: int = 15) -> datetime:
    """Arredonda `dt` para cima até o próximo múltiplo de `step_minutes`."""
    step_sec = step_minutes * 60
    ceiled = math.ceil(dt.timestamp() / step_sec) * step_sec
    return datetime.fromtimestamp(ceiled, UTC).astimezone(dt.tzinfo or UTC)


def _clamp_horizon_not_before(
    horizon: Interval, now: datetime, timezone_name: str
) -> Interval:
    """Impede alocação no passado aplicando corte inferior no próximo slot de 15 min."""
    zone = ZoneInfo(timezone_name)
    not_before = _ceil_to_minutes(now.astimezone(zone), 15)
    if horizon.end.timestamp() <= not_before.timestamp():
        raise HTTPException(
            status_code=422,
            detail=(
                "O período selecionado já passou. Escolha a semana atual ou uma data futura."
            ),
        )
    if horizon.start.timestamp() < not_before.timestamp():
        return Interval(start=not_before, end=horizon.end)
    return horizon


def _trim_past_free_windows(
    windows: list[Interval], now: datetime, timezone_name: str
) -> list[Interval]:
    """Remove janelas livres já encerradas e recorta o início da janela atual para `now`."""
    zone = ZoneInfo(timezone_name)
    now_zoned = now.astimezone(zone)
    now_ts = now_zoned.timestamp()
    trimmed: list[Interval] = []
    for win in windows:
        if win.end.timestamp() <= now_ts:
            continue
        if win.start.timestamp() < now_ts:
            trimmed.append(Interval(start=now_zoned, end=win.end))
        else:
            trimmed.append(win)
    return trimmed


def _overlaps_protected_sleep(interval: Interval, prefs: SessionPreferences) -> bool:
    sleep_slots = expand_sleep_slots(
        horizon=interval,
        timezone=prefs.timezone,
        sleep_start=prefs.sleep_start,
        sleep_end=prefs.sleep_end,
    )
    return any(overlaps(interval, sleep) for sleep in sleep_slots)


def _items_to_fixed_slots(items: list[ScheduleItemResponse]) -> list[ScheduleSlot]:
    slots: list[ScheduleSlot] = []
    for item in items:
        if not item.fixed:
            continue
        slot_kind = item.kind if item.kind != "study" else "other"
        slots.append(
            ScheduleSlot(
                slot_id=item.item_id,
                start=item.start,
                end=item.end,
                label=item.label,
                kind=cast(Any, slot_kind),
                fixed=True,
                modality=item.modality,
                allow_overlap=item.allow_overlap,
                buffer_before_minutes=item.buffer_before_minutes,
                buffer_after_minutes=item.buffer_after_minutes,
            )
        )
    return slots


def _items_to_all_busy_slots(items: list[ScheduleItemResponse]) -> list[ScheduleSlot]:
    """Converte todos os itens persistidos em slots ocupados para evitar sobreposição."""
    slots: list[ScheduleSlot] = []
    for item in items:
        slot_kind = item.kind if item.kind != "study" else "other"
        slots.append(
            ScheduleSlot(
                slot_id=item.item_id,
                start=item.start,
                end=item.end,
                label=item.label,
                kind=cast(Any, slot_kind),
                fixed=item.fixed,
                modality=item.modality,
                allow_overlap=item.allow_overlap,
                buffer_before_minutes=item.buffer_before_minutes,
                buffer_after_minutes=item.buffer_after_minutes,
            )
        )
    return slots


def _items_to_flexible_blocks(
    items: list[ScheduleItemResponse], horizon: Interval
) -> list[ProposedBlock]:
    h_start = horizon.start.timestamp()
    h_end = horizon.end.timestamp()
    blocks: list[ProposedBlock] = []
    for item in items:
        if item.fixed or item.kind != "study":
            continue
        if item.start.timestamp() < h_end and item.end.timestamp() > h_start:
            blocks.append(
                ProposedBlock(
                    goal_id=item.goal_id or item.item_id,
                    title=item.label,
                    start=item.start,
                    end=item.end,
                )
            )
    return blocks


def create_app(
    *,
    db_path: str | Path | None = None,
    orchestrator_provider: OrchestratorProvider | None = None,
    cors_origins: list[str] | None = None,
    now_provider: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Cria instância configurável da aplicação FastAPI do Vezo."""
    resolved_db: str | Path = (
        db_path if db_path is not None else os.getenv("VEZO_DB_PATH", "data/vezo.db")
    )
    store = VezoStore(resolved_db)
    default_manager = DefaultOrchestratorManager()
    provider = orchestrator_provider or default_manager.get
    clock: Callable[[], datetime] = now_provider or (lambda: datetime.now(UTC))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            default_manager.close()

    app = FastAPI(
        title="Vezo API — Assistente de Rotina Universitária",
        version="0.1.0",
        description=(
            "API FastAPI do MVP Vezo: sessões persistentes, CRUD de agenda com "
            "proteção de sono e eventos fixos, motor determinístico compartilhado "
            "(otimização e rebalanceamento com confirmação explícita) e chat RAG/multiagentes."
        ),
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.orchestrator_provider = provider

    origins = cors_origins
    if origins is None:
        raw_origins = os.getenv(
            "VEZO_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        )
        origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # =========================================================================
    # 1. HEALTH & SESSÕES (TASK-F4-02 #66)
    # =========================================================================

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    def health(store_dep: StoreDep) -> HealthResponse:
        qdrant_configured, qdrant_ok = _probe_qdrant_health()
        return HealthResponse(
            status="ok",
            db_ok=store_dep.ping(),
            qdrant_configured=qdrant_configured,
            qdrant_ok=qdrant_ok,
            llm_configured=bool(os.getenv("GROQ_API_KEY")),
        )

    @app.post(
        "/sessions",
        response_model=SessionResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["sessions"],
    )
    def create_session(
        response: Response,
        store_dep: StoreDep,
        payload: SessionCreateRequest | None = None,
    ) -> SessionResponse:
        session, raw_token = store_dep.create_session(payload)
        cookie_secure = os.getenv("VEZO_COOKIE_SECURE", "false").lower() == "true"
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_token,
            httponly=True,
            samesite="lax",
            secure=cookie_secure,
            path="/",
        )
        return SessionResponse(
            session_id=session.session_id,
            session_token=raw_token,
            schedule_version=session.schedule_version,
            preferences=session.preferences,
            created_at=session.created_at,
        )

    @app.get("/sessions/me", response_model=SessionResponse, tags=["sessions"])
    def get_current_session(session: SessionDep) -> SessionResponse:
        return SessionResponse(
            session_id=session.session_id,
            session_token=None,
            schedule_version=session.schedule_version,
            preferences=session.preferences,
            created_at=session.created_at,
        )

    @app.get("/preferences", response_model=SessionPreferences, tags=["preferences"])
    def get_preferences(session: SessionDep) -> SessionPreferences:
        return session.preferences

    @app.put("/preferences", response_model=SessionPreferences, tags=["preferences"])
    @app.patch("/preferences", response_model=SessionPreferences, tags=["preferences"])
    def update_preferences(
        payload: PreferencesUpdateRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> SessionPreferences:
        merged_data = session.preferences.model_dump()
        updates = payload.model_dump(exclude_none=True)
        merged_data.update(updates)
        try:
            validated = SessionPreferences.model_validate(merged_data)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc

        updated = store_dep.update_preferences(
            session.session_id, validated, bump_version=True
        )
        return updated.preferences

    # =========================================================================
    # 2. CRUD /schedule & PROTEÇÃO DE FIXOS/SONO (TASK-F4-03 #67)
    # =========================================================================

    @app.get("/schedule", response_model=ScheduleListResponse, tags=["schedule"])
    def list_schedule(
        session: SessionDep,
        store_dep: StoreDep,
        horizon_start: Annotated[datetime | None, Query()] = None,
        horizon_end: Annotated[datetime | None, Query()] = None,
    ) -> ScheduleListResponse:
        items = store_dep.list_schedule_items(session.session_id)
        fixed_slots = _items_to_fixed_slots(items)
        conflicts = detect_input_conflicts(fixed_slots)

        windows: list[Interval] = []
        if horizon_start is not None or horizon_end is not None:
            if horizon_start is None or horizon_end is None:
                raise HTTPException(
                    status_code=422,
                    detail="Informe horizon_start e horizon_end juntos.",
                )
            try:
                horizon = Interval(start=horizon_start, end=horizon_end)
                plan_req = PlanningRequest(
                    timezone=session.preferences.timezone,
                    horizon=horizon,
                    schedule_slots=_items_to_all_busy_slots(items),
                    sleep_start=session.preferences.sleep_start,
                    sleep_end=session.preferences.sleep_end,
                    buffer_minutes=session.preferences.buffer_minutes,
                    max_block_minutes=session.preferences.max_block_minutes,
                    min_block_minutes=session.preferences.min_block_minutes,
                )
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=exc.errors(),
                ) from exc
            windows = _trim_past_free_windows(
                free_windows(plan_req), clock(), session.preferences.timezone
            )

        return ScheduleListResponse(
            schedule_version=session.schedule_version,
            preferences=session.preferences,
            items=items,
            input_conflicts=conflicts,
            free_windows=windows,
        )

    @app.post(
        "/schedule",
        response_model=ScheduleItemResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["schedule"],
    )
    def create_schedule_item(
        payload: ScheduleItemCreate,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleItemResponse:
        if payload.kind == "sleep":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Períodos de sono protegido não podem ser criados como itens "
                    "avulsos; configure em PUT /preferences."
                ),
            )
        if _overlaps_protected_sleep(payload, session.preferences):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Intervalo invade a janela de sono protegido da sessão "
                    f"({session.preferences.sleep_start.strftime('%H:%M')}-"
                    f"{session.preferences.sleep_end.strftime('%H:%M')} "
                    f"{session.preferences.timezone})."
                ),
            )
        return store_dep.create_schedule_item(session.session_id, payload)

    @app.patch(
        "/schedule/{item_id}",
        response_model=ScheduleItemResponse,
        tags=["schedule"],
    )
    def update_schedule_item(
        item_id: str,
        payload: ScheduleItemUpdate,
        session: SessionDep,
        store_dep: StoreDep,
        force_fixed: Annotated[
            bool,
            Query(
                description="Exige autorização explícita para alterar compromissos fixos."
            ),
        ] = False,
    ) -> ScheduleItemResponse:
        existing = store_dep.get_schedule_item(session.session_id, item_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Item da agenda não encontrado nesta sessão.",
            )
        if existing.kind == "sleep" or (existing.fixed and not force_fixed):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Compromisso fixo ou período protegido bloqueado contra edição "
                    "direta."
                ),
            )

        merged_data = {
            "start": payload.start if payload.start is not None else existing.start,
            "end": payload.end if payload.end is not None else existing.end,
            "label": payload.label if payload.label is not None else existing.label,
            "kind": payload.kind if payload.kind is not None else existing.kind,
            "fixed": payload.fixed if payload.fixed is not None else existing.fixed,
            "modality": (
                payload.modality if payload.modality is not None else existing.modality
            ),
            "allow_overlap": (
                payload.allow_overlap
                if payload.allow_overlap is not None
                else existing.allow_overlap
            ),
            "goal_id": (
                payload.goal_id if payload.goal_id is not None else existing.goal_id
            ),
            "buffer_before_minutes": (
                payload.buffer_before_minutes
                if payload.buffer_before_minutes is not None
                else existing.buffer_before_minutes
            ),
            "buffer_after_minutes": (
                payload.buffer_after_minutes
                if payload.buffer_after_minutes is not None
                else existing.buffer_after_minutes
            ),
        }
        try:
            validated = ScheduleItemCreate.model_validate(merged_data)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc

        if validated.kind == "sleep" or _overlaps_protected_sleep(
            validated, session.preferences
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Atualização bloqueada: intervalo invade sono protegido.",
            )

        updated = store_dep.update_schedule_item(session.session_id, item_id, validated)
        assert updated is not None
        return updated

    @app.delete(
        "/schedule/{item_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["schedule"],
    )
    def delete_schedule_item(
        item_id: str,
        session: SessionDep,
        store_dep: StoreDep,
        force_fixed: Annotated[
            bool,
            Query(
                description="Exige autorização explícita para remover compromissos fixos."
            ),
        ] = False,
    ) -> Response:
        existing = store_dep.get_schedule_item(session.session_id, item_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Item da agenda não encontrado nesta sessão.",
            )
        if existing.kind == "sleep" or (existing.fixed and not force_fixed):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Compromisso fixo ou período protegido bloqueado contra remoção "
                    "direta."
                ),
            )
        store_dep.delete_schedule_item(session.session_id, item_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # =========================================================================
    # 2B. METAS DE ESTUDO PERSISTENTES (TASK-F1-07 / TASK-F1-09)
    # =========================================================================

    @app.get("/goals", response_model=list[StudyGoal], tags=["goals"])
    def list_goals(session: SessionDep, store_dep: StoreDep) -> list[StudyGoal]:
        return store_dep.list_study_goals(session.session_id)

    @app.post(
        "/goals",
        response_model=StudyGoal,
        status_code=status.HTTP_201_CREATED,
        tags=["goals"],
    )
    def upsert_goal(
        payload: StudyGoal,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> StudyGoal:
        return store_dep.upsert_study_goal(session.session_id, payload)

    @app.delete(
        "/goals/{goal_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["goals"],
    )
    def delete_goal(
        goal_id: str,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> Response:
        deleted = store_dep.delete_study_goal(session.session_id, goal_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Meta de estudo não encontrada nesta sessão.",
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # =========================================================================
    # 3. OTIMIZAÇÃO, REALOCAÇÃO & CONFIRMAÇÃO TRANSACIONAL (TASK-F4-05 #69)
    # =========================================================================

    @app.post(
        "/schedule/optimize",
        response_model=ScheduleProposalResponse,
        tags=["planning"],
    )
    def optimize_schedule(
        payload: OptimizeScheduleRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleProposalResponse:
        items = store_dep.list_schedule_items(session.session_id)
        prefs = session.preferences
        effective_horizon = _clamp_horizon_not_before(
            payload.horizon, clock(), prefs.timezone
        )
        try:
            plan_req = PlanningRequest(
                timezone=prefs.timezone,
                horizon=effective_horizon,
                schedule_slots=_items_to_all_busy_slots(items),
                study_goals=payload.study_goals,
                sleep_start=prefs.sleep_start,
                sleep_end=prefs.sleep_end,
                buffer_minutes=(
                    payload.buffer_minutes
                    if payload.buffer_minutes is not None
                    else prefs.buffer_minutes
                ),
                max_block_minutes=(
                    payload.max_block_minutes
                    if payload.max_block_minutes is not None
                    else prefs.max_block_minutes
                ),
                min_block_minutes=(
                    payload.min_block_minutes
                    if payload.min_block_minutes is not None
                    else prefs.min_block_minutes
                ),
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc

        proposal = plan(plan_req)
        assert proposal is not None
        violations = audit_plan(plan_req, proposal)
        if violations:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Falha na auditoria determinística do plano proposto.",
            )

        conflicts = detect_input_conflicts(_items_to_fixed_slots(items))
        record = store_dep.create_proposal(
            session_id=session.session_id,
            proposal_type="optimize",
            base_version=session.schedule_version,
            payload={
                "planning_request": plan_req.model_dump(mode="json"),
                "planning": proposal.model_dump(mode="json"),
            },
        )
        return ScheduleProposalResponse(
            proposal_id=record.proposal_id,
            proposal_type="optimize",
            status="pending",
            base_version=record.base_version,
            planning=proposal,
            input_conflicts=conflicts,
            created_at=record.created_at,
        )

    @app.post(
        "/schedule/reallocate",
        response_model=ScheduleProposalResponse,
        tags=["planning"],
    )
    def reallocate_schedule(
        payload: ReallocateScheduleRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleProposalResponse:
        items = store_dep.list_schedule_items(session.session_id)
        prefs = session.preferences
        effective_horizon = _clamp_horizon_not_before(
            payload.horizon, clock(), prefs.timezone
        )
        fixed_slots = _items_to_fixed_slots(items)
        existing_blocks = _items_to_flexible_blocks(items, effective_horizon)
        effective_goals = (
            payload.study_goals
            if payload.study_goals
            else store_dep.list_study_goals(session.session_id)
        )

        try:
            reb_req = RebalanceRequest(
                timezone=prefs.timezone,
                horizon=effective_horizon,
                schedule_slots=fixed_slots,
                disruptions=payload.disruptions,
                existing_blocks=existing_blocks,
                study_goals=effective_goals,
                sleep_start=prefs.sleep_start,
                sleep_end=prefs.sleep_end,
                buffer_minutes=(
                    payload.buffer_minutes
                    if payload.buffer_minutes is not None
                    else prefs.buffer_minutes
                ),
                max_block_minutes=(
                    payload.max_block_minutes
                    if payload.max_block_minutes is not None
                    else prefs.max_block_minutes
                ),
                min_block_minutes=(
                    payload.min_block_minutes
                    if payload.min_block_minutes is not None
                    else prefs.min_block_minutes
                ),
                disruption_note=payload.disruption_note,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc

        proposal = rebalance(reb_req)
        violations = audit_rebalance(reb_req, proposal)
        if violations:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Falha na auditoria determinística do rebalanceamento.",
            )

        record = store_dep.create_proposal(
            session_id=session.session_id,
            proposal_type="reallocate",
            base_version=session.schedule_version,
            payload={
                "rebalance_request": reb_req.model_dump(mode="json"),
                "rebalance": proposal.model_dump(mode="json"),
            },
        )
        return ScheduleProposalResponse(
            proposal_id=record.proposal_id,
            proposal_type="reallocate",
            status="pending",
            base_version=record.base_version,
            rebalance=proposal,
            input_conflicts=proposal.input_conflicts,
            created_at=record.created_at,
        )

    @app.post(
        "/schedule/proposals/{proposal_id}/confirm",
        response_model=ProposalActionResponse,
        tags=["planning"],
    )
    def confirm_proposal(
        proposal_id: str,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ProposalActionResponse:
        record = store_dep.get_proposal(session.session_id, proposal_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Proposta não encontrada nesta sessão.",
            )

        blocks_to_apply: list[ProposedBlock]
        replace_bounds: tuple[float, float] | None = None

        if record.proposal_type == "reallocate":
            reb_req = RebalanceRequest.model_validate(
                record.payload["rebalance_request"]
            )
            reb_prop = RebalanceProposal.model_validate(record.payload["rebalance"])
            if audit_rebalance(reb_req, reb_prop):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Proposta reprovada na reauditoria de invariantes.",
                )
            blocks_to_apply = reb_prop.proposed_blocks
            replace_bounds = (
                reb_req.horizon.start.timestamp(),
                reb_req.horizon.end.timestamp(),
            )
        else:
            plan_req = PlanningRequest.model_validate(
                record.payload["planning_request"]
            )
            plan_prop = PlanningProposal.model_validate(record.payload["planning"])
            if audit_plan(plan_req, plan_prop):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Proposta reprovada na reauditoria de invariantes.",
                )
            blocks_to_apply = plan_prop.proposed_blocks

        try:
            new_version, total_items = store_dep.confirm_proposal(
                session_id=session.session_id,
                proposal_id=proposal_id,
                blocks=blocks_to_apply,
                replace_flexible_in_horizon=replace_bounds,
            )
        except (ProposalStateError, VersionConflictError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

        return ProposalActionResponse(
            proposal_id=proposal_id,
            status="confirmed",
            schedule_version=new_version,
            applied_blocks=blocks_to_apply,
            items_count=total_items,
            message=(
                f"Proposta confirmada e aplicada ({len(blocks_to_apply)} blocos "
                "flexíveis gravados; sono e fixos preservados)."
            ),
        )

    @app.post(
        "/schedule/proposals/{proposal_id}/reject",
        response_model=ProposalActionResponse,
        tags=["planning"],
    )
    def reject_proposal(
        proposal_id: str,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ProposalActionResponse:
        record = store_dep.get_proposal(session.session_id, proposal_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Proposta não encontrada nesta sessão.",
            )
        try:
            version, total_items = store_dep.reject_proposal(
                session_id=session.session_id,
                proposal_id=proposal_id,
            )
        except ProposalStateError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

        return ProposalActionResponse(
            proposal_id=proposal_id,
            status="rejected",
            schedule_version=version,
            applied_blocks=[],
            items_count=total_items,
            message="Proposta rejeitada; agenda mantida sem alterações.",
        )

    # =========================================================================
    # 4. CHAT MULTIAGENTES & HISTÓRICO (TASK-F4-04 #68)
    # =========================================================================

    @app.post(
        "/documents/upload",
        tags=["documents"],
        status_code=201,
        response_model=DocumentUploadResponse,
    )
    async def upload_document(
        session: SessionDep, file: Annotated[UploadFile, File()]
    ) -> DocumentUploadResponse:
        from src.data_pipeline.ingestion import ingest_files
        from src.data_pipeline.retrieval import get_client, load_embedder

        filename = Path((file.filename or "").replace("\\", "/")).name
        if not filename or Path(filename).suffix.lower() not in {
            ".pdf",
            ".txt",
            ".docx",
            ".png",
            ".jpg",
            ".jpeg",
            ".ogg",
            ".mp3",
            ".wav",
            ".webm",
            ".m4a",
        }:
            raise HTTPException(status_code=400, detail="Extensão de arquivo inválida.")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / filename
            size = 0
            with path.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 10 * 1024 * 1024:
                        raise HTTPException(
                            status_code=413, detail="Arquivo excede 10 MB."
                        )
                    output.write(chunk)
            if not size:
                raise HTTPException(status_code=400, detail="Arquivo vazio.")
            try:
                client = get_client(create_if_missing=True)
                try:
                    embedder = await run_in_threadpool(load_embedder)
                    summary = await run_in_threadpool(
                        ingest_files,
                        [path],
                        collection_name="vezo_user_private",
                        user_id=session.session_id,
                        corpus_scope="private",
                        target_collection_scope="private",
                        client=client,
                        embedder=embedder,
                    )
                finally:
                    client.close()
            except PermissionError as exc:
                raise HTTPException(
                    status_code=403, detail="Operação de ingestão não permitida."
                ) from exc
            except Exception as exc:
                raise HTTPException(
                    status_code=503, detail="Serviço de ingestão indisponível."
                ) from exc
            if summary.failed_files or not (
                summary.processed_files or summary.skipped_unchanged
            ):
                raise HTTPException(
                    status_code=422, detail="Não foi possível extrair texto do arquivo."
                )
            return DocumentUploadResponse(
                filename=filename,
                chunks=summary.total_chunks_upserted,
                unchanged=bool(summary.skipped_unchanged),
            )

    @app.get("/documents", tags=["documents"], response_model=list[DocumentItem])
    def list_documents(session: SessionDep) -> list[DocumentItem]:
        from qdrant_client import models

        from src.data_pipeline.retrieval import get_client

        try:
            client = get_client()
            try:
                if not client.collection_exists("vezo_user_private"):
                    return []
                offset = None
                documents: dict[str, DocumentItem] = {}
                while True:
                    points, offset = client.scroll(
                        collection_name="vezo_user_private",
                        scroll_filter=models.Filter(
                            must=[
                                models.FieldCondition(
                                    key="user_id",
                                    match=models.MatchValue(value=session.session_id),
                                ),
                                models.FieldCondition(
                                    key="corpus_scope",
                                    match=models.MatchValue(value="private"),
                                ),
                            ]
                        ),
                        limit=256,
                        offset=offset,
                        with_payload=True,
                        with_vectors=False,
                    )
                    for point in points:
                        payload = point.payload or {}
                        source = str(payload.get("source", ""))
                        documents[source] = DocumentItem(
                            filename=source, created_at=payload.get("created_at")
                        )
                    if offset is None:
                        break
                return list(documents.values())
            finally:
                client.close()
        except FileNotFoundError:
            return []
        except Exception as exc:
            raise HTTPException(
                status_code=503, detail="Base de documentos indisponível."
            ) from exc

    @app.post("/chat/query", response_model=ChatQueryResponse, tags=["chat"])
    async def chat_query(
        request: Request,
        payload: ChatQueryRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ChatQueryResponse:
        items = (
            store_dep.list_schedule_items(session.session_id)
            if payload.include_session_schedule
            else []
        )
        prefs = session.preferences
        busy_slots = _items_to_all_busy_slots(items)
        fixed_conflicts = detect_input_conflicts(_items_to_fixed_slots(items))

        try:
            agent_req = AgentRequest(
                question=payload.question,
                timezone=prefs.timezone,
                schedule_slots=busy_slots,
                study_goals=payload.study_goals,
                horizon=payload.horizon,
                sleep_start=prefs.sleep_start,
                sleep_end=prefs.sleep_end,
                buffer_minutes=prefs.buffer_minutes,
                max_block_minutes=prefs.max_block_minutes,
                min_block_minutes=prefs.min_block_minutes,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc

        orch_provider: OrchestratorProvider = request.app.state.orchestrator_provider
        try:
            if orchestrator_provider is None:
                orchestrator = await run_in_threadpool(
                    default_manager.get, payload.scope, session.session_id
                )
            elif payload.scope == "demo":
                orchestrator = await run_in_threadpool(orch_provider)
            else:
                raise ServiceUnavailableError("Provedor privado não configurado.")
            try:
                result = await run_in_threadpool(orchestrator.run, agent_req)
            finally:
                if orchestrator_provider is None:
                    orchestrator.research.retriever.close()
        except ServiceUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Serviço de consulta indisponível no momento; "
                    "nenhuma resposta foi inventada e nenhuma agenda foi alterada."
                ),
            ) from exc

        if result.status == "error":
            raw_msg = result.error.get("message") if result.error else None
            if raw_msg and "HTTP 429" in raw_msg:
                detail_msg = (
                    "O assistente atingiu temporariamente o limite de consultas do "
                    "provedor de IA (HTTP 429). Aguarde alguns segundos e tente "
                    "novamente; nenhuma resposta foi inventada e nenhuma agenda foi alterada."
                )
            else:
                detail_msg = (
                    raw_msg
                    or "Falha temporária no fluxo multiagente; nenhuma agenda foi alterada."
                )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=detail_msg,
            )

        citations: list[CitationItem] = []
        if result.retrieval is not None:
            cited_ids = set(result.retrieval.citations)
            selected_chunks = [
                c
                for c in result.retrieval.chunks
                if not cited_ids or c.source_id in cited_ids
            ]
            if result.status == "completed":
                citations = [
                    CitationItem(
                        source_id=c.source_id,
                        source=c.source,
                        title=c.title,
                        page_or_time=c.page_or_time,
                        text=c.text,
                        score=c.score,
                        task_type=c.task_type,
                    )
                    for c in selected_chunks
                ]

        planning_proposal: PlanningProposal | None = None
        proposal_id: str | None = None
        if (
            result.status == "completed"
            and result.proposal is not None
            and result.proposal.planning is not None
        ):
            planning_proposal = result.proposal.planning
            plan_req = PlanningRequest(
                timezone=agent_req.timezone,
                schedule_slots=agent_req.schedule_slots,
                study_goals=agent_req.study_goals,
                horizon=agent_req.horizon,
                sleep_start=agent_req.sleep_start,
                sleep_end=agent_req.sleep_end,
                buffer_minutes=agent_req.buffer_minutes,
                max_block_minutes=agent_req.max_block_minutes,
                min_block_minutes=agent_req.min_block_minutes,
            )
            prop_record = store_dep.create_proposal(
                session_id=session.session_id,
                proposal_type="chat",
                base_version=session.schedule_version,
                payload={
                    "planning_request": plan_req.model_dump(mode="json"),
                    "planning": planning_proposal.model_dump(mode="json"),
                },
            )
            proposal_id = prop_record.proposal_id

        abstained = result.status == "abstained"
        limitations = (
            list(result.proposal.limitations) if result.proposal is not None else []
        )
        gaps = list(result.retrieval.gaps) if result.retrieval is not None else []

        store_dep.append_chat_message(
            session_id=session.session_id,
            role="user",
            content=payload.question,
            metadata={"run_id": result.run_id},
        )
        store_dep.append_chat_message(
            session_id=session.session_id,
            role="assistant",
            content=result.final_answer,
            metadata={
                "run_id": result.run_id,
                "status": result.status,
                "abstained": abstained,
                "proposal_id": proposal_id,
                "citations": [c.model_dump(mode="json") for c in citations],
            },
        )

        return ChatQueryResponse(
            run_id=result.run_id,
            status=result.status,
            abstained=abstained,
            answer=result.final_answer,
            citations=citations,
            limitations=limitations,
            gaps=gaps,
            input_conflicts=fixed_conflicts,
            planning=planning_proposal,
            proposal_id=proposal_id,
            llm_calls=result.metrics.llm_calls,
            total_latency_ms=result.metrics.total_latency_ms,
        )

    @app.get(
        "/chat/history",
        response_model=list[ChatHistoryMessage],
        tags=["chat"],
    )
    def get_chat_history(
        session: SessionDep,
        store_dep: StoreDep,
    ) -> list[ChatHistoryMessage]:
        return store_dep.list_chat_history(session.session_id)

    return app


app = create_app()
