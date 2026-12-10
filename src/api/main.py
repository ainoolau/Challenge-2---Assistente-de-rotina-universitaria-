"""Aplicação FastAPI do Vezo: sessões persistentes, CRUD /schedule, planejamento e chat."""

from __future__ import annotations

import ipaddress
import math
import os
import re
import tempfile
import threading
import time as time_mod
import urllib.request
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, cast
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

from src.agents.llm import StructuredLLM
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

from .blob_sync import AzureBlobSqliteSync
from .dependencies import (
    SESSION_COOKIE_NAME,
    AuthenticatedSessionDep,
    CurrentTokenDep,
    DefaultOrchestratorManager,
    OrchestratorProvider,
    ServiceUnavailableError,
    SessionDep,
    StoreDep,
)
from .document_import import (
    extract_schedule_from_document_text,
    read_all_private_documents_text,
    read_private_document_text,
)
from .ics_export import (
    build_calendar,
    default_recurring_export_horizon,
    filter_items_in_horizon,
)
from .recurrence import (
    PY_TO_WEEKDAY_CODE,
    expand_rules_in_horizon,
    parse_recurring_item_id,
    resolve_recurring_occurrence,
    validate_rule_against_sleep,
)
from .schedule_sync import SCHEDULE_MIRROR_SOURCE, ScheduleMirrorSyncer
from .schemas import (
    ChatHistoryMessage,
    ChatQueryRequest,
    ChatQueryResponse,
    CitationItem,
    DocumentDeleteResponse,
    DocumentItem,
    DocumentUploadResponse,
    HealthResponse,
    OptimizeScheduleRequest,
    PairingCodeResponse,
    PreferencesUpdateRequest,
    ProposalActionResponse,
    ReallocateScheduleRequest,
    RecurrenceDayEntry,
    ScheduleImportActionResponse,
    ScheduleImportExtractRequest,
    ScheduleImportFromMessageRequest,
    ScheduleImportOperationResponse,
    ScheduleImportProposalResponse,
    ScheduleItemCreate,
    ScheduleItemResponse,
    ScheduleItemUpdate,
    ScheduleListResponse,
    ScheduleProposalResponse,
    ScheduleRuleCreate,
    ScheduleRuleListResponse,
    ScheduleRuleResponse,
    ScheduleRuleUpdate,
    SessionCreateRequest,
    SessionDeviceInfo,
    SessionDevicesResponse,
    SessionLinkRequest,
    SessionLogoutResponse,
    SessionPreferences,
    SessionResponse,
    SessionRevokeOthersResponse,
    SessionRevokeResponse,
)
from .storage import (
    ProposalStateError,
    VersionConflictError,
    VezoStore,
    hash_session_token,
)

ICS_MAX_HORIZON_DAYS = 366
SCHEDULE_MAX_HORIZON_DAYS = 62
PLANNING_MAX_HORIZON_DAYS = 14
DEFAULT_SESSION_COOKIE_MAX_AGE = 30 * 24 * 60 * 60  # 30 dias
PAIRING_CODE_TTL_SECONDS = 300
PAIRING_GENERATE_LIMIT = 5
PAIRING_GENERATE_WINDOW_SECONDS = 300
PAIRING_LINK_IP_LIMIT = 10
PAIRING_LINK_GLOBAL_LIMIT = 60
PAIRING_LINK_WINDOW_SECONDS = 300


def _extract_client_ip(request: Request) -> str:
    """Extrai IP real atrás de proxy reverso (Vercel + Azure Ingress)."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        for raw_part in xff.split(","):
            candidate = raw_part.strip()
            if not candidate:
                continue
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                continue
    x_real_ip = request.headers.get("x-real-ip", "").strip()
    if x_real_ip:
        try:
            return str(ipaddress.ip_address(x_real_ip))
        except ValueError:
            pass
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class _SlidingWindowRateLimiter:
    """Rate limiter leve em memória (sliding window, thread-safe)."""

    def __init__(self, now_fn: Callable[[], float] | None = None) -> None:
        self._now_fn = now_fn or time_mod.monotonic
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_many(self, checks: list[tuple[str, int, int]]) -> tuple[bool, int]:
        """Valida e registra atomicamente múltiplos baldes `(key, limit, window_s)`."""
        with self._lock:
            now = self._now_fn()
            if len(self._buckets) > 10_000:
                stale_keys = [
                    k
                    for k, q in self._buckets.items()
                    if not q or (now - q[-1]) > PAIRING_LINK_WINDOW_SECONDS * 2
                ]
                for k in stale_keys:
                    del self._buckets[k]

            resolved: list[tuple[str, deque[float], int, int]] = []
            for key, limit, window in checks:
                bucket = self._buckets.get(key)
                if bucket is None:
                    bucket = deque()
                    self._buckets[key] = bucket
                cutoff = now - window
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                resolved.append((key, bucket, limit, window))

            max_retry = 0
            for _key, bucket, limit, window in resolved:
                if len(bucket) >= limit:
                    retry = max(1, math.ceil(bucket[0] + window - now))
                    if retry > max_retry:
                        max_retry = retry
            if max_retry > 0:
                return False, max_retry

            for _key, bucket, _limit, _window in resolved:
                bucket.append(now)
            return True, 0


def _cookie_settings() -> tuple[bool, int]:
    cookie_secure = os.getenv("VEZO_COOKIE_SECURE", "false").lower() == "true"
    raw_max_age = os.getenv("VEZO_COOKIE_MAX_AGE", str(DEFAULT_SESSION_COOKIE_MAX_AGE))
    try:
        max_age = max(60, int(raw_max_age))
    except ValueError:
        max_age = DEFAULT_SESSION_COOKIE_MAX_AGE
    return cookie_secure, max_age


def _set_session_cookie(response: Response, raw_token: str) -> None:
    cookie_secure, max_age = _cookie_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=cookie_secure,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    cookie_secure, _ = _cookie_settings()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        samesite="lax",
        secure=cookie_secure,
        httponly=True,
    )


def _format_mb_limit(limit_bytes: int) -> str:
    mb = limit_bytes / (1024 * 1024)
    return f"{int(mb)} MB" if mb.is_integer() else f"{mb:.1f} MB"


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


def _overlaps_protected_sleep(
    interval: Interval,
    prefs: SessionPreferences,
    buffer_before_minutes: int = 0,
    buffer_after_minutes: int = 0,
) -> bool:
    effective = Interval(
        start=datetime.fromtimestamp(
            interval.start.timestamp() - buffer_before_minutes * 60,
            tz=interval.start.tzinfo,
        ),
        end=datetime.fromtimestamp(
            interval.end.timestamp() + buffer_after_minutes * 60, tz=interval.end.tzinfo
        ),
    )
    sleep_slots = expand_sleep_slots(
        horizon=effective,
        timezone=prefs.timezone,
        sleep_start=prefs.sleep_start,
        sleep_end=prefs.sleep_end,
    )
    return any(overlaps(effective, sleep) for sleep in sleep_slots)


def _default_schedule_horizon(now: datetime, timezone_name: str) -> Interval:
    """Horizonte padrão `[hoje - 7d, hoje + 35d]` para expandir regras quando não informado."""
    zone = ZoneInfo(timezone_name)
    today = now.astimezone(zone).date()
    return Interval(
        start=datetime.combine(today - timedelta(days=7), time(0, 0), zone),
        end=datetime.combine(today + timedelta(days=36), time(0, 0), zone),
    )


def _default_chat_horizon(now: datetime, timezone_name: str) -> Interval:
    """Horizonte padrão de 14 dias a partir de hoje para expandir regras no chat."""
    zone = ZoneInfo(timezone_name)
    today = now.astimezone(zone).date()
    return Interval(
        start=datetime.combine(today, time(0, 0), zone),
        end=datetime.combine(today + timedelta(days=14), time(0, 0), zone),
    )


def _merge_schedule_items(
    single_items: list[ScheduleItemResponse],
    recurring_items: list[ScheduleItemResponse],
) -> list[ScheduleItemResponse]:
    merged = [*single_items, *recurring_items]
    merged.sort(key=lambda i: (i.start.timestamp(), i.end.timestamp(), i.item_id))
    return merged


def _expand_session_rules(
    store_dep: VezoStore,
    session_id: str,
    timezone_name: str,
    horizon: Interval,
) -> tuple[list[ScheduleItemResponse], list[ScheduleRuleResponse]]:
    rules = store_dep.list_schedule_rules(session_id)
    if not rules:
        return [], rules
    exceptions = store_dep.list_rule_exceptions(session_id)
    expanded = expand_rules_in_horizon(rules, exceptions, horizon, timezone_name)
    return expanded, rules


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


class _NoStoreAuthenticatedMiddleware:
    """Middleware ASGI puro que evita cache de respostas autenticadas (sem BaseHTTPMiddleware)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("path") in ("/", "/health"):
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                lower_keys = {k.lower() for k, _ in headers}
                if b"cache-control" not in lower_keys:
                    headers.append((b"cache-control", b"no-store, private"))
                vary_idx = next(
                    (i for i, (k, _) in enumerate(headers) if k.lower() == b"vary"),
                    None,
                )
                if vary_idx is None:
                    headers.append((b"vary", b"Cookie"))
                elif b"cookie" not in headers[vary_idx][1].lower():
                    headers[vary_idx] = (
                        headers[vary_idx][0],
                        headers[vary_idx][1] + b", Cookie",
                    )
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _is_db_on_persistent_mount(db_path: Path) -> bool:
    """Detecta no Linux se o diretório do SQLite está em um mount dedicado (ex.: Azure Files em /data)."""
    mounts_file = Path("/proc/mounts")
    if not mounts_file.is_file():
        return False
    try:
        resolved = str(db_path.resolve().parent)
        best_mount = ""
        best_fstype = ""
        for line in mounts_file.read_text(
            encoding="utf-8", errors="ignore"
        ).splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            mount_point = parts[1].replace("\\040", " ")
            fstype = parts[2]
            if resolved == mount_point or resolved.startswith(
                mount_point.rstrip("/") + "/"
            ):
                if len(mount_point) > len(best_mount):
                    best_mount = mount_point
                    best_fstype = fstype
        return bool(
            best_mount
            and best_mount != "/"
            and best_fstype not in {"overlay", "tmpfs", "ramfs", "rootfs"}
        )
    except OSError:
        return False


def _resolved_git_sha() -> str:
    raw = os.getenv("VEZO_GIT_SHA", "dev").strip()
    return raw[:7] if raw else "dev"


def create_app(
    *,
    db_path: str | Path | None = None,
    orchestrator_provider: OrchestratorProvider | None = None,
    cors_origins: list[str] | None = None,
    now_provider: Callable[[], datetime] | None = None,
    schedule_syncer: ScheduleMirrorSyncer | None = None,
    import_llm_provider: Callable[[], StructuredLLM] | None = None,
    document_reader: Callable[[str, str], str] | None = None,
    blob_sync: AzureBlobSqliteSync | None = None,
) -> FastAPI:
    """Cria instância configurável da aplicação FastAPI do Vezo."""
    resolved_db: str | Path = (
        db_path if db_path is not None else os.getenv("VEZO_DB_PATH", "data/vezo.db")
    )
    resolved_blob_sync = (
        blob_sync
        if blob_sync is not None
        else (AzureBlobSqliteSync.from_env() if db_path is None else None)
    )
    store = VezoStore(resolved_db, blob_sync=resolved_blob_sync)
    default_manager = DefaultOrchestratorManager()
    provider = orchestrator_provider or default_manager.get
    clock: Callable[[], datetime] = now_provider or (lambda: datetime.now(UTC))
    syncer = schedule_syncer or ScheduleMirrorSyncer()
    explicit_syncer = schedule_syncer is not None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        store.restore_from_remote()
        try:
            yield
        finally:
            store.flush_to_remote()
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
    app.state.now_provider = clock
    rate_limiter = _SlidingWindowRateLimiter(
        now_fn=(lambda: clock().timestamp())
        if now_provider is not None
        else time_mod.monotonic
    )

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
        expose_headers=["Content-Disposition", "Retry-After"],
    )
    app.add_middleware(_NoStoreAuthenticatedMiddleware)

    # =========================================================================
    # 1. HEALTH & SESSÕES (TASK-F4-02 #66)
    # =========================================================================

    @app.get("/", tags=["health"])
    def root() -> dict[str, str]:
        """Rota raiz leve (200 OK) para healthchecks de plataformas Docker (ex.: HF Spaces)."""
        return {
            "service": "vezo-api",
            "version": "0.1.0",
            "status": "ok",
            "health": "/health",
            "docs": "/docs",
        }

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    def health(store_dep: StoreDep) -> HealthResponse:
        qdrant_configured, qdrant_ok = _probe_qdrant_health()
        db_persistent = (
            _is_db_on_persistent_mount(store_dep.db_path)
            or store_dep.is_remote_persistence_healthy()
        )
        return HealthResponse(
            status="ok",
            git_sha=_resolved_git_sha(),
            db_ok=store_dep.ping(),
            db_persistent=db_persistent,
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
        if payload is None or not payload.consent_accepted:
            raise HTTPException(
                status_code=422,
                detail=(
                    "O consentimento explícito (LGPD) é obrigatório para iniciar uma sessão."
                ),
            )
        session, raw_token = store_dep.create_session(payload, now=clock())
        _set_session_cookie(response, raw_token)
        return SessionResponse(
            session_id=session.session_id,
            session_token=raw_token,
            schedule_version=session.schedule_version,
            preferences=session.preferences,
            created_at=session.created_at,
        )

    @app.post(
        "/sessions/pairing-code",
        response_model=PairingCodeResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["sessions"],
    )
    def create_pairing_code(
        session: SessionDep,
        store_dep: StoreDep,
    ) -> PairingCodeResponse:
        """Gera código curto único (`XXXX-XXXX-XXXX`, 5 min) para conectar outro dispositivo."""
        allowed, retry_after = rate_limiter.check_many(
            [
                (
                    f"pair_gen:{session.session_id}",
                    PAIRING_GENERATE_LIMIT,
                    PAIRING_GENERATE_WINDOW_SECONDS,
                )
            ]
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Muitos códigos gerados em sequência. "
                    "Aguarde alguns instantes e tente novamente."
                ),
                headers={"Retry-After": str(retry_after)},
            )
        code, expires_at = store_dep.create_pairing_code(
            session.session_id,
            ttl_seconds=PAIRING_CODE_TTL_SECONDS,
            now=clock(),
        )
        return PairingCodeResponse(
            code=code,
            expires_at=expires_at,
            expires_in_seconds=PAIRING_CODE_TTL_SECONDS,
            pair_path=f"/conectar#code={code}",
        )

    @app.post(
        "/sessions/link",
        response_model=SessionResponse,
        tags=["sessions"],
    )
    def link_session_device(
        request: Request,
        response: Response,
        payload: SessionLinkRequest,
        store_dep: StoreDep,
    ) -> SessionResponse:
        """Pareia um novo dispositivo usando código curto de uso único e emite cookie HttpOnly."""
        client_ip = _extract_client_ip(request)
        allowed, retry_after = rate_limiter.check_many(
            [
                (
                    f"pair_link_ip:{client_ip}",
                    PAIRING_LINK_IP_LIMIT,
                    PAIRING_LINK_WINDOW_SECONDS,
                ),
                (
                    "pair_link_global",
                    PAIRING_LINK_GLOBAL_LIMIT,
                    PAIRING_LINK_WINDOW_SECONDS,
                ),
            ]
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Muitas tentativas de conexão. "
                    "Aguarde alguns instantes e tente novamente."
                ),
                headers={"Retry-After": str(retry_after)},
            )
        linked = store_dep.redeem_pairing_code(
            payload.code,
            device_label=payload.device_label or "Dispositivo conectado",
            now=clock(),
        )
        if linked is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Código inválido ou expirado.",
            )
        session, raw_token = linked
        _set_session_cookie(response, raw_token)
        return SessionResponse(
            session_id=session.session_id,
            session_token=None,
            schedule_version=session.schedule_version,
            preferences=session.preferences,
            created_at=session.created_at,
        )

    @app.get(
        "/sessions/devices",
        response_model=SessionDevicesResponse,
        tags=["sessions"],
    )
    def list_session_devices(
        session: SessionDep,
        raw_token: CurrentTokenDep,
        store_dep: StoreDep,
    ) -> SessionDevicesResponse:
        """Lista os dispositivos conectados à sessão atual (sem expor tokens ou hashes completos)."""
        raw_devices = store_dep.list_session_devices(
            session.session_id,
            current_token_hash=hash_session_token(raw_token),
        )
        devices = [SessionDeviceInfo(**item) for item in raw_devices]
        return SessionDevicesResponse(devices=devices, total=len(devices))

    @app.delete(
        "/sessions/devices/others",
        response_model=SessionRevokeOthersResponse,
        tags=["sessions"],
    )
    def revoke_other_devices(
        session: SessionDep,
        raw_token: CurrentTokenDep,
        store_dep: StoreDep,
    ) -> SessionRevokeOthersResponse:
        """Desconecta todos os outros dispositivos mantendo apenas o aparelho atual."""
        revoked = store_dep.revoke_other_tokens(session.session_id, raw_token)
        remaining = len(store_dep.list_session_devices(session.session_id))
        return SessionRevokeOthersResponse(
            revoked_count=revoked,
            remaining_devices=remaining,
        )

    @app.post(
        "/sessions/logout",
        response_model=SessionLogoutResponse,
        tags=["sessions"],
    )
    def logout_current_device(
        response: Response,
        session: AuthenticatedSessionDep,
        raw_token: CurrentTokenDep,
        store_dep: StoreDep,
    ) -> SessionLogoutResponse:
        """Desconecta apenas este dispositivo, preservando a rotina nos demais aparelhos."""
        store_dep.revoke_single_token(session.session_id, raw_token)
        _clear_session_cookie(response)
        return SessionLogoutResponse(
            status="logged_out",
            message=(
                "Dispositivo desconectado. Sua rotina permanece preservada "
                "nos demais dispositivos conectados."
            ),
        )

    @app.get("/sessions/me", response_model=SessionResponse, tags=["sessions"])
    def get_current_session(
        request: Request,
        response: Response,
        session: AuthenticatedSessionDep,
    ) -> SessionResponse:
        cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
        if cookie_token and session.preferences.consent_accepted:
            # Sliding expiration: renova o cookie persistente para usuários ativos.
            _set_session_cookie(response, cookie_token)
        return SessionResponse(
            session_id=session.session_id,
            session_token=None,
            schedule_version=session.schedule_version,
            preferences=session.preferences,
            created_at=session.created_at,
        )

    @app.delete(
        "/sessions/me",
        response_model=SessionRevokeResponse,
        tags=["sessions"],
    )
    async def revoke_current_session(
        response: Response,
        session: AuthenticatedSessionDep,
        store_dep: StoreDep,
    ) -> SessionRevokeResponse:
        """Revoga consentimento LGPD e apaga todos os dados da sessão (Qdrant + SQLite + cookie)."""
        from qdrant_client import models

        from src.data_pipeline.ingestion import ensure_payload_indexes
        from src.data_pipeline.retrieval import get_client

        def _purge_private_vectors() -> int:
            try:
                client = get_client()
            except FileNotFoundError:
                return 0
            try:
                if not client.collection_exists("vezo_user_private"):
                    return 0
                ensure_payload_indexes(client, "vezo_user_private")
                user_filter = models.Filter(
                    must=[
                        models.FieldCondition(
                            key="user_id",
                            match=models.MatchValue(value=session.session_id),
                        )
                    ]
                )
                deleted = 0
                offset = None
                while True:
                    points, offset = client.scroll(
                        collection_name="vezo_user_private",
                        scroll_filter=user_filter,
                        limit=256,
                        offset=offset,
                        with_payload=False,
                        with_vectors=False,
                    )
                    deleted += len(points)
                    if offset is None:
                        break
                if deleted > 0:
                    client.delete(
                        collection_name="vezo_user_private",
                        points_selector=models.FilterSelector(filter=user_filter),
                        wait=True,
                    )
                return deleted
            finally:
                client.close()

        try:
            qdrant_deleted = await run_in_threadpool(_purge_private_vectors)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Não foi possível apagar os documentos privados na base vetorial agora. "
                    "Tente novamente em instantes para garantir exclusão completa."
                ),
            ) from exc

        syncer.invalidate(session.session_id)
        deleted = store_dep.delete_session(session.session_id)
        _clear_session_cookie(response)
        return SessionRevokeResponse(
            status="revoked",
            session_deleted=deleted,
            qdrant_points_deleted=qdrant_deleted,
            message="Consentimento revogado. Todos os dados da sua sessão foram apagados.",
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
        if payload.consent_accepted is False:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Não é possível desmarcar o consentimento e continuar usando o Vezo. "
                    "Para revogar o consentimento e apagar seus dados, use DELETE /sessions/me."
                ),
            )
        merged_data = session.preferences.model_dump()
        updates = payload.model_dump(exclude_none=True)
        merged_data.update(updates)
        merged_data["consent_accepted"] = True
        merged_data["consent_timestamp"] = session.preferences.consent_timestamp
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
        single_items = store_dep.list_schedule_items(session.session_id)
        prefs = session.preferences
        windows: list[Interval] = []
        rules: list[ScheduleRuleResponse]

        if horizon_start is not None or horizon_end is not None:
            if horizon_start is None or horizon_end is None:
                raise HTTPException(
                    status_code=422,
                    detail="Informe horizon_start e horizon_end juntos.",
                )
            try:
                horizon = Interval(start=horizon_start, end=horizon_end)
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=_validation_error_detail(exc),
                ) from exc
            horizon_seconds = horizon.end.timestamp() - horizon.start.timestamp()
            if horizon_seconds > SCHEDULE_MAX_HORIZON_DAYS * 86400:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Horizonte máximo permitido em GET /schedule: "
                        f"{SCHEDULE_MAX_HORIZON_DAYS} dias."
                    ),
                )
            filtered_single = filter_items_in_horizon(single_items, horizon)
            recurring_items, rules = _expand_session_rules(
                store_dep, session.session_id, prefs.timezone, horizon
            )
            items = _merge_schedule_items(filtered_single, recurring_items)

            if horizon_seconds <= PLANNING_MAX_HORIZON_DAYS * 86400:
                try:
                    plan_req = PlanningRequest(
                        timezone=prefs.timezone,
                        horizon=horizon,
                        schedule_slots=_items_to_all_busy_slots(items),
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
                windows = _trim_past_free_windows(
                    free_windows(plan_req), clock(), prefs.timezone
                )
        else:
            default_horizon = _default_schedule_horizon(clock(), prefs.timezone)
            recurring_items, rules = _expand_session_rules(
                store_dep, session.session_id, prefs.timezone, default_horizon
            )
            items = _merge_schedule_items(single_items, recurring_items)

        fixed_slots = _items_to_fixed_slots(items)
        conflicts = detect_input_conflicts(fixed_slots)

        return ScheduleListResponse(
            schedule_version=session.schedule_version,
            preferences=prefs,
            items=items,
            rules=rules,
            input_conflicts=conflicts,
            free_windows=windows,
        )

    @app.get(
        "/schedule/rules",
        response_model=ScheduleRuleListResponse,
        tags=["schedule"],
    )
    def list_schedule_rules(
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleRuleListResponse:
        rules = store_dep.list_schedule_rules(session.session_id)
        return ScheduleRuleListResponse(
            rules=rules,
            schedule_version=session.schedule_version,
        )

    @app.post(
        "/schedule/rules",
        response_model=ScheduleRuleResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["schedule"],
    )
    def create_schedule_rule(
        payload: ScheduleRuleCreate,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleRuleResponse:
        if payload.kind == "sleep":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Períodos de sono protegido não podem ser criados como regras "
                    "recorrentes; configure em PUT /preferences."
                ),
            )
        prefs = session.preferences
        effective_start = (
            payload.start_date
            if payload.start_date is not None
            else clock().astimezone(ZoneInfo(prefs.timezone)).date()
        )
        if payload.until_date is not None and payload.until_date < effective_start:
            raise HTTPException(
                status_code=422,
                detail="until_date deve ser igual ou posterior a start_date.",
            )
        try:
            validate_rule_against_sleep(
                payload.day_entries,
                prefs.sleep_start,
                prefs.sleep_end,
                prefs.timezone,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        created = store_dep.create_schedule_rule(
            session.session_id,
            payload,
            effective_start_date=effective_start,
        )
        syncer.invalidate(session.session_id)
        return created

    @app.patch(
        "/schedule/rules/{rule_id}",
        response_model=ScheduleRuleResponse,
        tags=["schedule"],
    )
    def update_schedule_rule(
        rule_id: str,
        payload: ScheduleRuleUpdate,
        session: SessionDep,
        store_dep: StoreDep,
        force_fixed: Annotated[
            bool,
            Query(description="Exige autorização explícita para alterar regras fixas."),
        ] = False,
    ) -> ScheduleRuleResponse:
        existing = store_dep.get_schedule_rule(session.session_id, rule_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Regra recorrente não encontrada nesta sessão.",
            )
        if existing.kind == "sleep" or (existing.fixed and not force_fixed):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Regra fixa ou período protegido bloqueado contra edição direta."
                ),
            )

        next_until = (
            None
            if payload.clear_until_date
            else (
                payload.until_date
                if payload.until_date is not None
                else existing.until_date
            )
        )
        merged_data = {
            "label": payload.label if payload.label is not None else existing.label,
            "kind": payload.kind if payload.kind is not None else existing.kind,
            "fixed": payload.fixed if payload.fixed is not None else existing.fixed,
            "allow_overlap": (
                payload.allow_overlap
                if payload.allow_overlap is not None
                else existing.allow_overlap
            ),
            "start_date": (
                payload.start_date
                if payload.start_date is not None
                else existing.start_date
            ),
            "until_date": next_until,
            "day_entries": (
                payload.day_entries
                if payload.day_entries is not None
                else existing.day_entries
            ),
        }
        try:
            validated = ScheduleRuleCreate.model_validate(merged_data)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc

        if validated.kind == "sleep":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Períodos de sono protegido não podem ser definidos como regras "
                    "recorrentes; configure em PUT /preferences."
                ),
            )

        prefs = session.preferences
        try:
            validate_rule_against_sleep(
                validated.day_entries,
                prefs.sleep_start,
                prefs.sleep_end,
                prefs.timezone,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        updated = store_dep.update_schedule_rule(
            session.session_id,
            rule_id,
            validated,
            effective_start_date=validated.start_date,
        )
        assert updated is not None
        syncer.invalidate(session.session_id)
        return updated

    @app.delete(
        "/schedule/rules/{rule_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["schedule"],
    )
    def delete_schedule_rule(
        rule_id: str,
        session: SessionDep,
        store_dep: StoreDep,
        force_fixed: Annotated[
            bool,
            Query(description="Exige autorização explícita para remover regras fixas."),
        ] = False,
    ) -> Response:
        existing = store_dep.get_schedule_rule(session.session_id, rule_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Regra recorrente não encontrada nesta sessão.",
            )
        if existing.kind == "sleep" or (existing.fixed and not force_fixed):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Regra fixa ou período protegido bloqueado contra remoção direta."
                ),
            )
        store_dep.delete_schedule_rule(session.session_id, rule_id)
        syncer.invalidate(session.session_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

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
        if _overlaps_protected_sleep(
            payload,
            session.preferences,
            payload.buffer_before_minutes,
            payload.buffer_after_minutes,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Horário ou deslocamento (ida/volta) invade a janela de sono protegido da sessão "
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
        scope: Annotated[
            Literal["occurrence", "series"],
            Query(
                description=(
                    "Escopo da alteração para ocorrências recorrentes: apenas esta "
                    "ocorrência ('occurrence') ou toda a série ('series')."
                )
            ),
        ] = "occurrence",
    ) -> ScheduleItemResponse:
        parsed_rec = parse_recurring_item_id(item_id)
        if parsed_rec is not None:
            rule_id, occ_date, entry_idx = parsed_rec
            rule = store_dep.get_schedule_rule(session.session_id, rule_id)
            if rule is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Item da agenda não encontrado nesta sessão.",
                )
            prefs = session.preferences
            exceptions = store_dep.list_rule_exceptions(session.session_id, rule_id)
            occ_item = resolve_recurring_occurrence(
                rule, exceptions, occ_date, entry_idx, prefs.timezone
            )
            if occ_item is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Ocorrência recorrente não encontrada nesta sessão.",
                )
            is_protected_fixed = rule.fixed if scope == "series" else occ_item.fixed
            if occ_item.kind == "sleep" or (is_protected_fixed and not force_fixed):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Compromisso fixo ou período protegido bloqueado contra edição "
                        "direta."
                    ),
                )

            if scope == "series":
                zone = ZoneInfo(prefs.timezone)
                next_entries = list(rule.day_entries)
                cur_entry = next_entries[entry_idx]
                next_weekday = cur_entry.weekday
                next_start_time = cur_entry.start_time
                next_end_time = cur_entry.end_time
                if payload.start is not None or payload.end is not None:
                    cand_start = (
                        payload.start if payload.start is not None else occ_item.start
                    )
                    cand_end = payload.end if payload.end is not None else occ_item.end
                    try:
                        Interval(start=cand_start, end=cand_end)
                    except ValidationError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail=_validation_error_detail(exc),
                        ) from exc
                    local_start = cand_start.astimezone(zone)
                    local_end = cand_end.astimezone(zone)
                    if local_start.date() != local_end.date():
                        raise HTTPException(
                            status_code=422,
                            detail=(
                                "Ocorrência recorrente deve começar e terminar no "
                                "mesmo dia local."
                            ),
                        )
                    next_weekday = PY_TO_WEEKDAY_CODE[local_start.weekday()]
                    next_start_time = local_start.time().replace(tzinfo=None)
                    next_end_time = local_end.time().replace(tzinfo=None)

                try:
                    next_entries[entry_idx] = RecurrenceDayEntry(
                        weekday=next_weekday,
                        start_time=next_start_time,
                        end_time=next_end_time,
                        modality=(
                            payload.modality
                            if payload.modality is not None
                            else cur_entry.modality
                        ),
                        buffer_before_minutes=(
                            payload.buffer_before_minutes
                            if payload.buffer_before_minutes is not None
                            else cur_entry.buffer_before_minutes
                        ),
                        buffer_after_minutes=(
                            payload.buffer_after_minutes
                            if payload.buffer_after_minutes is not None
                            else cur_entry.buffer_after_minutes
                        ),
                    )
                    validated_rule = ScheduleRuleCreate(
                        label=(
                            payload.label if payload.label is not None else rule.label
                        ),
                        kind=(payload.kind if payload.kind is not None else rule.kind),
                        fixed=(
                            payload.fixed if payload.fixed is not None else rule.fixed
                        ),
                        allow_overlap=(
                            payload.allow_overlap
                            if payload.allow_overlap is not None
                            else rule.allow_overlap
                        ),
                        start_date=rule.start_date,
                        until_date=rule.until_date,
                        day_entries=next_entries,
                    )
                except ValidationError as exc:
                    raise HTTPException(
                        status_code=422,
                        detail=_validation_error_detail(exc),
                    ) from exc

                if validated_rule.kind == "sleep":
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Atualização bloqueada: intervalo invade sono protegido.",
                    )
                try:
                    validate_rule_against_sleep(
                        validated_rule.day_entries,
                        prefs.sleep_start,
                        prefs.sleep_end,
                        prefs.timezone,
                    )
                except ValueError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=str(exc),
                    ) from exc

                updated_rule = store_dep.update_schedule_rule(
                    session.session_id,
                    rule_id,
                    validated_rule,
                    effective_start_date=rule.start_date,
                )
                assert updated_rule is not None
                syncer.invalidate(session.session_id)
                updated_exceptions = store_dep.list_rule_exceptions(
                    session.session_id, rule_id
                )
                resolved_occ_date = (
                    payload.start.astimezone(zone).date().isoformat()
                    if payload.start is not None
                    else occ_date
                )
                resolved = resolve_recurring_occurrence(
                    updated_rule,
                    updated_exceptions,
                    resolved_occ_date,
                    entry_idx,
                    prefs.timezone,
                )
                if resolved is not None:
                    return resolved
                # Fallback seguro se data mudou para fora da janela anterior
                return ScheduleItemResponse(
                    item_id=item_id,
                    start=payload.start or occ_item.start,
                    end=payload.end or occ_item.end,
                    label=updated_rule.label,
                    kind=updated_rule.kind,
                    fixed=updated_rule.fixed,
                    modality=updated_rule.day_entries[entry_idx].modality,
                    allow_overlap=updated_rule.allow_overlap,
                    goal_id=None,
                    buffer_before_minutes=updated_rule.day_entries[
                        entry_idx
                    ].buffer_before_minutes,
                    buffer_after_minutes=updated_rule.day_entries[
                        entry_idx
                    ].buffer_after_minutes,
                    created_at=updated_rule.created_at,
                    updated_at=updated_rule.updated_at,
                    rule_id=updated_rule.rule_id,
                    is_recurring=True,
                    occurrence_date=resolved_occ_date,
                )

            merged_occ = {
                "start": payload.start if payload.start is not None else occ_item.start,
                "end": payload.end if payload.end is not None else occ_item.end,
                "label": payload.label if payload.label is not None else occ_item.label,
                "kind": payload.kind if payload.kind is not None else occ_item.kind,
                "fixed": payload.fixed if payload.fixed is not None else occ_item.fixed,
                "modality": (
                    payload.modality
                    if payload.modality is not None
                    else occ_item.modality
                ),
                "allow_overlap": (
                    payload.allow_overlap
                    if payload.allow_overlap is not None
                    else occ_item.allow_overlap
                ),
                "goal_id": (
                    payload.goal_id if payload.goal_id is not None else occ_item.goal_id
                ),
                "buffer_before_minutes": (
                    payload.buffer_before_minutes
                    if payload.buffer_before_minutes is not None
                    else occ_item.buffer_before_minutes
                ),
                "buffer_after_minutes": (
                    payload.buffer_after_minutes
                    if payload.buffer_after_minutes is not None
                    else occ_item.buffer_after_minutes
                ),
            }
            try:
                validated_occ = ScheduleItemCreate.model_validate(merged_occ)
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=_validation_error_detail(exc),
                ) from exc

            if validated_occ.kind == "sleep" or _overlaps_protected_sleep(
                validated_occ,
                prefs,
                validated_occ.buffer_before_minutes,
                validated_occ.buffer_after_minutes,
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Atualização bloqueada: horário ou deslocamento (ida/volta) invade o sono protegido.",
                )

            exc_rec = store_dep.upsert_rule_exception(
                session_id=session.session_id,
                rule_id=rule_id,
                occurrence_date=occ_date,
                entry_index=entry_idx,
                action="override",
                override={
                    "start": validated_occ.start.isoformat(),
                    "end": validated_occ.end.isoformat(),
                    "label": validated_occ.label,
                    "kind": validated_occ.kind,
                    "fixed": validated_occ.fixed,
                    "modality": validated_occ.modality,
                    "allow_overlap": validated_occ.allow_overlap,
                    "goal_id": validated_occ.goal_id,
                    "buffer_before_minutes": validated_occ.buffer_before_minutes,
                    "buffer_after_minutes": validated_occ.buffer_after_minutes,
                },
            )
            syncer.invalidate(session.session_id)
            return ScheduleItemResponse(
                item_id=item_id,
                start=validated_occ.start,
                end=validated_occ.end,
                label=validated_occ.label,
                kind=validated_occ.kind,
                fixed=validated_occ.fixed,
                modality=validated_occ.modality,
                allow_overlap=validated_occ.allow_overlap,
                goal_id=validated_occ.goal_id,
                buffer_before_minutes=validated_occ.buffer_before_minutes,
                buffer_after_minutes=validated_occ.buffer_after_minutes,
                created_at=rule.created_at,
                updated_at=exc_rec.created_at,
                rule_id=rule_id,
                is_recurring=True,
                occurrence_date=occ_date,
            )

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
            validated,
            session.preferences,
            validated.buffer_before_minutes,
            validated.buffer_after_minutes,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Atualização bloqueada: horário ou deslocamento (ida/volta) invade o sono protegido.",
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
        scope: Annotated[
            Literal["occurrence", "series"],
            Query(
                description=(
                    "Escopo da remoção para ocorrências recorrentes: apenas esta "
                    "ocorrência ('occurrence') ou toda a série ('series')."
                )
            ),
        ] = "occurrence",
    ) -> Response:
        parsed_rec = parse_recurring_item_id(item_id)
        if parsed_rec is not None:
            rule_id, occ_date, entry_idx = parsed_rec
            rule = store_dep.get_schedule_rule(session.session_id, rule_id)
            if rule is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Item da agenda não encontrado nesta sessão.",
                )
            exceptions = store_dep.list_rule_exceptions(session.session_id, rule_id)
            occ_item = resolve_recurring_occurrence(
                rule, exceptions, occ_date, entry_idx, session.preferences.timezone
            )
            if occ_item is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Ocorrência recorrente não encontrada nesta sessão.",
                )
            is_protected_fixed = rule.fixed if scope == "series" else occ_item.fixed
            if occ_item.kind == "sleep" or (is_protected_fixed and not force_fixed):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Compromisso fixo ou período protegido bloqueado contra "
                        "remoção direta."
                    ),
                )
            if scope == "series":
                store_dep.delete_schedule_rule(session.session_id, rule_id)
            else:
                store_dep.upsert_rule_exception(
                    session_id=session.session_id,
                    rule_id=rule_id,
                    occurrence_date=occ_date,
                    entry_index=entry_idx,
                    action="skip",
                    override=None,
                )
            syncer.invalidate(session.session_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)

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
    # 2A. EXPORTAÇÃO ICALENDAR (.ics) (TASK-F4-06 #70)
    # =========================================================================

    @app.get(
        "/schedule/export.ics",
        tags=["schedule"],
        response_class=Response,
        responses={
            200: {
                "content": {"text/calendar": {}},
                "description": "Agenda da sessão em iCalendar (RFC 5545).",
            }
        },
    )
    def export_schedule_ics(
        session: SessionDep,
        store_dep: StoreDep,
        horizon_start: Annotated[datetime | None, Query()] = None,
        horizon_end: Annotated[datetime | None, Query()] = None,
        include_sleep: Annotated[
            bool,
            Query(description="Inclui as janelas de sono protegido como eventos."),
        ] = False,
    ) -> Response:
        """Exporta a agenda (somente leitura) para Google Agenda, Apple ou Outlook."""
        horizon: Interval | None = None
        if horizon_start is not None or horizon_end is not None:
            if horizon_start is None or horizon_end is None:
                raise HTTPException(
                    status_code=422,
                    detail="Informe horizon_start e horizon_end juntos.",
                )
            try:
                horizon = Interval(start=horizon_start, end=horizon_end)
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422, detail=_validation_error_detail(exc)
                ) from exc
            if horizon.end - horizon.start > timedelta(days=ICS_MAX_HORIZON_DAYS):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Período de exportação muito longo; use no máximo "
                        f"{ICS_MAX_HORIZON_DAYS} dias."
                    ),
                )

        prefs = session.preferences
        single_items = filter_items_in_horizon(
            store_dep.list_schedule_items(session.session_id), horizon
        )
        export_horizon = horizon or default_recurring_export_horizon(
            clock(), prefs.timezone
        )
        recurring_items, _rules = _expand_session_rules(
            store_dep, session.session_id, prefs.timezone, export_horizon
        )
        items = _merge_schedule_items(single_items, recurring_items)

        sleep_slots: list[Interval] = []
        if include_sleep:
            if horizon is not None:
                sleep_horizon = horizon
            else:
                if not items:
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "Informe horizon_start e horizon_end para exportar o sono "
                            "protegido em uma agenda vazia."
                        ),
                    )
                zone = ZoneInfo(prefs.timezone)
                first_day = min(it.start.astimezone(zone).date() for it in items)
                last_day = max(it.end.astimezone(zone).date() for it in items)
                sleep_horizon = Interval(
                    start=datetime.combine(first_day, time(0, 0), zone),
                    end=datetime.combine(
                        last_day + timedelta(days=1), time(0, 0), zone
                    ),
                )
                if sleep_horizon.end - sleep_horizon.start > timedelta(
                    days=ICS_MAX_HORIZON_DAYS
                ):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "A agenda cobre mais de "
                            f"{ICS_MAX_HORIZON_DAYS} dias; informe horizon_start e "
                            "horizon_end para incluir o sono protegido."
                        ),
                    )
            sleep_slots = [
                slot
                for slot in expand_sleep_slots(
                    horizon=sleep_horizon,
                    timezone=prefs.timezone,
                    sleep_start=prefs.sleep_start,
                    sleep_end=prefs.sleep_end,
                )
                if overlaps(slot, sleep_horizon)
            ]

        content = build_calendar(
            items,
            timezone_name=prefs.timezone,
            now=clock(),
            sleep_slots=sleep_slots,
        )
        return Response(
            content=content,
            media_type="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="vezo-agenda.ics"',
                "Cache-Control": "no-store",
            },
        )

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
        single_items = store_dep.list_schedule_items(session.session_id)
        prefs = session.preferences
        effective_horizon = _clamp_horizon_not_before(
            payload.horizon, clock(), prefs.timezone
        )
        recurring_items: list[ScheduleItemResponse] = []
        if (
            effective_horizon.end.timestamp() - effective_horizon.start.timestamp()
            <= PLANNING_MAX_HORIZON_DAYS * 86400
        ):
            recurring_items, _rules = _expand_session_rules(
                store_dep, session.session_id, prefs.timezone, effective_horizon
            )
        items = _merge_schedule_items(single_items, recurring_items)
        zone = ZoneInfo(prefs.timezone)
        excluded_slots = [
            ScheduleSlot(
                slot_id=f"excl-{day_str}",
                start=datetime.combine(date.fromisoformat(day_str), time(0, 0), zone),
                end=datetime.combine(
                    date.fromisoformat(day_str) + timedelta(days=1), time(0, 0), zone
                ),
                label="Dia evitado pelo usuário",
                kind="other",
                fixed=True,
                modality="remoto",
            )
            for day_str in payload.excluded_dates
        ]
        try:
            plan_req = PlanningRequest(
                timezone=prefs.timezone,
                horizon=effective_horizon,
                schedule_slots=[*_items_to_all_busy_slots(items), *excluded_slots],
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

        proposal = plan(plan_req, spread_across_days=payload.spread_across_days)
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
        single_items = store_dep.list_schedule_items(session.session_id)
        prefs = session.preferences
        effective_horizon = _clamp_horizon_not_before(
            payload.horizon, clock(), prefs.timezone
        )
        recurring_items: list[ScheduleItemResponse] = []
        if (
            effective_horizon.end.timestamp() - effective_horizon.start.timestamp()
            <= PLANNING_MAX_HORIZON_DAYS * 86400
        ):
            recurring_items, _rules = _expand_session_rules(
                store_dep, session.session_id, prefs.timezone, effective_horizon
            )
        all_items = _merge_schedule_items(single_items, recurring_items)
        fixed_slots = _items_to_fixed_slots(all_items)
        existing_blocks = _items_to_flexible_blocks(single_items, effective_horizon)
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

        for disruption in payload.disruptions:
            if disruption.kind == "sleep" or _overlaps_protected_sleep(
                disruption,
                prefs,
                disruption.buffer_before_minutes,
                disruption.buffer_after_minutes,
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Horário ou deslocamento (ida/volta) do imprevisto '{disruption.label}' invade a janela de sono "
                        f"protegido ({prefs.sleep_start.strftime('%H:%M')}-"
                        f"{prefs.sleep_end.strftime('%H:%M')})."
                    ),
                )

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
        disruptions_to_add: list[ScheduleSlot] | None = None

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
            for disruption in reb_req.disruptions:
                if disruption.kind == "sleep" or _overlaps_protected_sleep(
                    disruption,
                    session.preferences,
                    disruption.buffer_before_minutes,
                    disruption.buffer_after_minutes,
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Imprevisto '{disruption.label}' bloqueado: "
                            "horário ou deslocamento (ida/volta) invade o sono protegido da sessão."
                        ),
                    )
            blocks_to_apply = reb_prop.proposed_blocks
            replace_bounds = (
                reb_req.horizon.start.timestamp(),
                reb_req.horizon.end.timestamp(),
            )
            disruptions_to_add = list(reb_req.disruptions)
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
                disruptions_to_add=disruptions_to_add,
            )
        except (ProposalStateError, VersionConflictError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

        if disruptions_to_add:
            syncer.invalidate(session.session_id)
            confirm_msg = (
                f"Imprevisto(s) registrado(s) ({len(disruptions_to_add)}) e "
                f"{len(blocks_to_apply)} bloco(s) de estudo realocados na agenda "
                "(sono e fixos preservados)."
            )
        else:
            confirm_msg = (
                f"Proposta confirmada e aplicada ({len(blocks_to_apply)} blocos "
                "flexíveis gravados; sono e fixos preservados)."
            )

        return ProposalActionResponse(
            proposal_id=proposal_id,
            status="confirmed",
            schedule_version=new_version,
            applied_blocks=blocks_to_apply,
            items_count=total_items,
            message=confirm_msg,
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
        from qdrant_client import models

        from src.data_pipeline.ingestion import ensure_payload_indexes, ingest_files
        from src.data_pipeline.limits import (
            MAX_PRIVATE_CHUNKS,
            MAX_PRIVATE_DOCUMENTS,
            MAX_UPLOAD_BYTES_BY_EXT,
        )
        from src.data_pipeline.retrieval import get_client, load_embedder

        filename = Path((file.filename or "").replace("\\", "/")).name
        if filename.lower() == SCHEDULE_MIRROR_SOURCE:
            raise HTTPException(
                status_code=400,
                detail="Nome de arquivo reservado para o espelho automático da agenda.",
            )
        ext = Path(filename).suffix.lower() if filename else ""
        if not filename or ext not in MAX_UPLOAD_BYTES_BY_EXT:
            raise HTTPException(status_code=400, detail="Extensão de arquivo inválida.")
        max_bytes = MAX_UPLOAD_BYTES_BY_EXT[ext]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / filename
            size = 0
            with path.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=(
                                f"Arquivo excede o limite de {_format_mb_limit(max_bytes)} "
                                f"para arquivos {ext.upper()}."
                            ),
                        )
                    output.write(chunk)
            if not size:
                raise HTTPException(status_code=400, detail="Arquivo vazio.")
            try:
                client = get_client(create_if_missing=True)
                try:
                    # Verifica cota de documentos e chunks privados da sessão antes de ingerir.
                    if client.collection_exists("vezo_user_private"):
                        ensure_payload_indexes(client, "vezo_user_private")
                        existing_sources: set[str] = set()
                        existing_other_chunks = 0
                        offset = None
                        while True:
                            pts, offset = client.scroll(
                                collection_name="vezo_user_private",
                                scroll_filter=models.Filter(
                                    must=[
                                        models.FieldCondition(
                                            key="user_id",
                                            match=models.MatchValue(
                                                value=session.session_id
                                            ),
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
                            for pt in pts:
                                src = str((pt.payload or {}).get("source", ""))
                                if not src or src == SCHEDULE_MIRROR_SOURCE:
                                    continue
                                existing_sources.add(src)
                                if src != filename:
                                    existing_other_chunks += 1
                            if offset is None:
                                break
                        if (
                            filename not in existing_sources
                            and len(existing_sources) >= MAX_PRIVATE_DOCUMENTS
                        ):
                            raise HTTPException(
                                status_code=422,
                                detail=(
                                    f"Limite de {MAX_PRIVATE_DOCUMENTS} arquivos na sessão atingido. "
                                    "Remova um arquivo antigo em Meus Arquivos para enviar outro."
                                ),
                            )
                        if existing_other_chunks >= MAX_PRIVATE_CHUNKS:
                            raise HTTPException(
                                status_code=422,
                                detail=(
                                    "Limite total de conteúdo da sessão atingido. "
                                    "Remova arquivos antigos em Meus Arquivos para continuar."
                                ),
                            )

                    summary = await run_in_threadpool(
                        ingest_files,
                        [path],
                        collection_name="vezo_user_private",
                        user_id=session.session_id,
                        corpus_scope="private",
                        target_collection_scope="private",
                        client=client,
                        embedder_factory=load_embedder,
                    )
                finally:
                    client.close()
            except HTTPException:
                raise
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
                detail = (
                    summary.validation_errors[0]
                    if summary.validation_errors
                    else "Não foi possível extrair texto legível do arquivo."
                )
                raise HTTPException(status_code=422, detail=detail)
            return DocumentUploadResponse(
                filename=filename,
                chunks=summary.total_chunks_upserted,
                unchanged=bool(summary.skipped_unchanged),
            )

    @app.delete(
        "/documents/{filename:path}",
        tags=["documents"],
        response_model=DocumentDeleteResponse,
    )
    async def delete_document(
        filename: str,
        session: SessionDep,
    ) -> DocumentDeleteResponse:
        """Remove um documento enviado pelo usuário da coleção privada da sessão."""
        from qdrant_client import models

        from src.data_pipeline.ingestion import ensure_payload_indexes
        from src.data_pipeline.retrieval import get_client

        clean_name = Path(filename.replace("\\", "/")).name
        if not clean_name or clean_name.lower() == SCHEDULE_MIRROR_SOURCE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Nome de documento inválido para remoção.",
            )

        def _delete_points() -> int:
            try:
                client = get_client()
            except FileNotFoundError:
                return 0
            try:
                if not client.collection_exists("vezo_user_private"):
                    return 0
                ensure_payload_indexes(client, "vezo_user_private")
                doc_filter = models.Filter(
                    must=[
                        models.FieldCondition(
                            key="user_id",
                            match=models.MatchValue(value=session.session_id),
                        ),
                        models.FieldCondition(
                            key="corpus_scope",
                            match=models.MatchValue(value="private"),
                        ),
                        models.FieldCondition(
                            key="source",
                            match=models.MatchValue(value=clean_name),
                        ),
                    ]
                )
                count = 0
                offset = None
                while True:
                    pts, offset = client.scroll(
                        collection_name="vezo_user_private",
                        scroll_filter=doc_filter,
                        limit=256,
                        offset=offset,
                        with_payload=False,
                        with_vectors=False,
                    )
                    count += len(pts)
                    if offset is None:
                        break
                if count > 0:
                    client.delete(
                        collection_name="vezo_user_private",
                        points_selector=models.FilterSelector(filter=doc_filter),
                        wait=True,
                    )
                return count
            finally:
                client.close()

        try:
            deleted_points = await run_in_threadpool(_delete_points)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Base de documentos indisponível no momento.",
            ) from exc

        if deleted_points == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Documento não encontrado em Meus Arquivos.",
            )
        return DocumentDeleteResponse(
            filename=clean_name,
            deleted_points=deleted_points,
            message=f'"{clean_name}" foi removido de Meus Arquivos.',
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
                        if not source or source == SCHEDULE_MIRROR_SOURCE:
                            continue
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

    @app.post(
        "/documents/extract-schedule",
        response_model=ScheduleImportProposalResponse,
        tags=["documents", "planning"],
    )
    async def extract_schedule_from_document(
        payload: ScheduleImportExtractRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleImportProposalResponse:
        filename = Path(payload.filename.replace("\\", "/")).name
        if not filename or filename.lower() == SCHEDULE_MIRROR_SOURCE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Informe o nome de um documento enviado pelo usuário.",
            )

        def _load_doc_text() -> str:
            if document_reader is not None:
                return document_reader(session.session_id, filename)
            from src.data_pipeline.retrieval import get_client

            client = get_client()
            try:
                return read_private_document_text(
                    client, session_id=session.session_id, filename=filename
                )
            finally:
                client.close()

        try:
            doc_text = await run_in_threadpool(_load_doc_text)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Documento não encontrado em Meus Documentos.",
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Base de documentos indisponível no momento.",
            ) from exc

        if not doc_text.strip():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Documento não encontrado ou sem texto extraído nesta sessão.",
            )

        now_dt = clock()
        single_items = store_dep.list_schedule_items(session.session_id)
        import_horizon = Interval(
            start=now_dt,
            end=now_dt + timedelta(days=31),
        )
        recurring_items, _ = _expand_session_rules(
            store_dep, session.session_id, session.preferences.timezone, import_horizon
        )
        existing_items = _merge_schedule_items(single_items, recurring_items)
        llm_factory = import_llm_provider or (
            lambda: default_manager.get_llm(max_tokens=3500)
        )
        try:
            llm = await run_in_threadpool(llm_factory)
            summary, operations, warnings = await run_in_threadpool(
                extract_schedule_from_document_text,
                llm,
                filename=filename,
                document_text=doc_text,
                existing_items=existing_items,
                preferences=session.preferences,
                now=now_dt,
                user_instruction=payload.user_instruction,
            )
        except ServiceUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            raw_msg = str(exc)
            if "429" in raw_msg:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        "Limite temporário do provedor de IA (HTTP 429). "
                        "Aguarde alguns segundos e tente novamente; nenhuma agenda foi alterada."
                    ),
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Não foi possível extrair compromissos deste documento no momento; "
                    "nenhuma agenda foi alterada."
                ),
            ) from exc

        if not operations:
            return ScheduleImportProposalResponse(
                proposal_id=None,
                filename=filename,
                status="empty",
                base_version=session.schedule_version,
                summary=summary,
                operations=[],
                warnings=warnings,
                created_at=None,
            )

        record = store_dep.create_proposal(
            session_id=session.session_id,
            proposal_type="document_import",
            base_version=session.schedule_version,
            payload={
                "filename": filename,
                "summary": summary,
                "operations": [op.model_dump(mode="json") for op in operations],
                "warnings": warnings,
            },
        )
        return ScheduleImportProposalResponse(
            proposal_id=record.proposal_id,
            filename=filename,
            status="pending",
            base_version=record.base_version,
            summary=summary,
            operations=operations,
            warnings=warnings,
            created_at=record.created_at,
        )

    @app.post(
        "/schedule/imports/from-message",
        response_model=ScheduleImportProposalResponse,
        tags=["chat", "planning"],
    )
    async def extract_schedule_from_chat_message(
        payload: ScheduleImportFromMessageRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleImportProposalResponse:
        now_dt = clock()
        single_items = store_dep.list_schedule_items(session.session_id)
        import_horizon = Interval(
            start=now_dt,
            end=now_dt + timedelta(days=31),
        )
        recurring_items, _ = _expand_session_rules(
            store_dep, session.session_id, session.preferences.timezone, import_horizon
        )
        existing_items = _merge_schedule_items(single_items, recurring_items)

        explicit_filename = (
            Path(payload.filename.replace("\\", "/")).name if payload.filename else None
        )

        def _load_session_docs() -> tuple[list[str], str]:
            if document_reader is not None:
                if explicit_filename:
                    txt = document_reader(session.session_id, explicit_filename)
                    return ([explicit_filename], txt) if txt.strip() else ([], "")
                return [], ""
            if import_llm_provider is not None:
                return [], ""
            from src.data_pipeline.retrieval import get_client

            client = get_client()
            try:
                return read_all_private_documents_text(
                    client,
                    session_id=session.session_id,
                    filename=explicit_filename,
                )
            finally:
                client.close()

        doc_filenames: list[str] = []
        docs_text = ""
        try:
            doc_filenames, docs_text = await run_in_threadpool(_load_session_docs)
        except Exception:
            doc_filenames, docs_text = [], ""

        use_private_docs = False
        if docs_text.strip():
            if explicit_filename:
                use_private_docs = True
            else:
                msg_low = payload.message.casefold()
                doc_hints = (
                    "documento",
                    "arquivo",
                    "anexo",
                    "pdf",
                    "imagem",
                    "print",
                    "foto",
                    "escala",
                    "grade",
                    "plano",
                    "edital",
                    "rotina",
                    "plantão",
                    "plantao",
                    "residência",
                    "residencia",
                    "sou a ",
                    "sou o ",
                    "meu nome",
                    "extrai",
                    "import",
                )
                if any(hint in msg_low for hint in doc_hints):
                    use_private_docs = True
                else:
                    # Verifica se algum nome/disciplina (>=4 letras) citado na mensagem existe nos documentos.
                    docs_low = docs_text.casefold()
                    tokens = [
                        tok
                        for tok in re.findall(r"[a-zà-öø-ÿ]{4,}", msg_low)
                        if tok
                        not in {
                            "para",
                            "como",
                            "hoje",
                            "amanha",
                            "amanhã",
                            "semana",
                            "agenda",
                            "minha",
                            "meus",
                            "minhas",
                            "todos",
                            "todas",
                            "toda",
                            "todo",
                            "essa",
                            "esse",
                            "esta",
                            "este",
                            "aqui",
                            "marca",
                            "marcar",
                            "coloca",
                            "colocar",
                            "adiciona",
                            "adicionar",
                            "horário",
                            "horario",
                            "horários",
                            "horarios",
                        }
                    ]
                    if any(tok in docs_low for tok in tokens):
                        use_private_docs = True

        llm_factory = import_llm_provider or (
            lambda: default_manager.get_llm(max_tokens=3500)
        )
        if use_private_docs:
            source_label = (
                doc_filenames[0]
                if len(doc_filenames) == 1
                else f"Meus Arquivos ({len(doc_filenames)})"
            )
            extraction_text = docs_text
            extraction_instruction: str | None = payload.message
        else:
            source_label = "Mensagem no chat"
            extraction_text = payload.message
            extraction_instruction = None

        try:
            llm = await run_in_threadpool(llm_factory)
            summary, operations, warnings = await run_in_threadpool(
                extract_schedule_from_document_text,
                llm,
                filename=source_label,
                document_text=extraction_text,
                existing_items=existing_items,
                preferences=session.preferences,
                now=now_dt,
                user_instruction=extraction_instruction,
            )
        except ServiceUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            raw_msg = str(exc)
            if "429" in raw_msg:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        "Limite temporário do provedor de IA (HTTP 429). "
                        "Aguarde alguns segundos e tente novamente; nenhuma agenda foi alterada."
                    ),
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Não foi possível interpretar a alteração na agenda no momento; "
                    "nenhuma agenda foi alterada."
                ),
            ) from exc

        store_dep.append_chat_message(
            session_id=session.session_id,
            role="user",
            content=payload.message,
            metadata={"source": "schedule_command"},
        )

        if not operations:
            store_dep.append_chat_message(
                session_id=session.session_id,
                role="assistant",
                content=summary,
                metadata={"source": "schedule_command", "abstained": False},
            )
            return ScheduleImportProposalResponse(
                proposal_id=None,
                filename=source_label,
                status="empty",
                base_version=session.schedule_version,
                summary=summary,
                operations=[],
                warnings=warnings,
                created_at=None,
            )

        record = store_dep.create_proposal(
            session_id=session.session_id,
            proposal_type="document_import",
            base_version=session.schedule_version,
            payload={
                "filename": source_label,
                "summary": summary,
                "operations": [op.model_dump(mode="json") for op in operations],
                "warnings": warnings,
            },
        )
        store_dep.append_chat_message(
            session_id=session.session_id,
            role="assistant",
            content=summary,
            metadata={
                "source": "schedule_command",
                "abstained": False,
                "proposal_id": record.proposal_id,
            },
        )
        return ScheduleImportProposalResponse(
            proposal_id=record.proposal_id,
            filename=source_label,
            status="pending",
            base_version=record.base_version,
            summary=summary,
            operations=operations,
            warnings=warnings,
            created_at=record.created_at,
        )

    @app.post(
        "/schedule/imports/{proposal_id}/confirm",
        response_model=ScheduleImportActionResponse,
        tags=["planning"],
    )
    def confirm_import_proposal(
        proposal_id: str,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleImportActionResponse:
        record = store_dep.get_proposal(session.session_id, proposal_id)
        if record is None or record.proposal_type != "document_import":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Proposta de importação não encontrada nesta sessão.",
            )
        if record.status != "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Proposta já resolvida com status '{record.status}'.",
            )
        if session.schedule_version != record.base_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "A agenda foi modificada após a extração desta proposta. "
                    "Extraia novamente antes de confirmar."
                ),
            )

        operations = [
            ScheduleImportOperationResponse.model_validate(raw)
            for raw in record.payload.get("operations", [])
        ]
        for op in operations:
            if op.action in ("add", "update") and op.item is not None:
                if op.item.kind == "sleep" or _overlaps_protected_sleep(
                    op.item,
                    session.preferences,
                    op.item.buffer_before_minutes,
                    op.item.buffer_after_minutes,
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Operação sobre '{op.item.label}' bloqueada: "
                            "horário ou deslocamento (ida/volta) invade o sono protegido da sessão."
                        ),
                    )

        try:
            new_version, added, updated, removed, total_items = (
                store_dep.confirm_import_proposal(
                    session_id=session.session_id,
                    proposal_id=proposal_id,
                    operations=operations,
                )
            )
        except (ProposalStateError, VersionConflictError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

        syncer.invalidate(session.session_id)
        parts: list[str] = []
        if added:
            parts.append(f"{added} adicionado(s)")
        if updated:
            parts.append(f"{updated} alterado(s)")
        if removed:
            parts.append(f"{removed} removido(s)")
        summary_changes = ", ".join(parts) if parts else "nenhuma alteração aplicada"
        return ScheduleImportActionResponse(
            proposal_id=proposal_id,
            status="confirmed",
            schedule_version=new_version,
            added_count=added,
            updated_count=updated,
            removed_count=removed,
            items_count=total_items,
            message=f"Agenda atualizada após confirmação ({summary_changes}).",
        )

    @app.post(
        "/schedule/imports/{proposal_id}/reject",
        response_model=ScheduleImportActionResponse,
        tags=["planning"],
    )
    def reject_import_proposal(
        proposal_id: str,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ScheduleImportActionResponse:
        record = store_dep.get_proposal(session.session_id, proposal_id)
        if record is None or record.proposal_type != "document_import":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Proposta de importação não encontrada nesta sessão.",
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

        return ScheduleImportActionResponse(
            proposal_id=proposal_id,
            status="rejected",
            schedule_version=version,
            added_count=0,
            updated_count=0,
            removed_count=0,
            items_count=total_items,
            message="Sugestão de importação descartada; agenda mantida sem alterações.",
        )

    @app.post("/chat/query", response_model=ChatQueryResponse, tags=["chat"])
    async def chat_query(
        request: Request,
        payload: ChatQueryRequest,
        session: SessionDep,
        store_dep: StoreDep,
    ) -> ChatQueryResponse:
        prefs = session.preferences
        single_items: list[ScheduleItemResponse] = []
        rules: list[ScheduleRuleResponse] = []
        recurring_items: list[ScheduleItemResponse] = []
        if payload.include_session_schedule:
            single_items = store_dep.list_schedule_items(session.session_id)
            chat_horizon = payload.horizon or _default_chat_horizon(
                clock(), prefs.timezone
            )
            if (
                chat_horizon.end.timestamp() - chat_horizon.start.timestamp()
                <= PLANNING_MAX_HORIZON_DAYS * 86400
            ):
                recurring_items, rules = _expand_session_rules(
                    store_dep, session.session_id, prefs.timezone, chat_horizon
                )
            else:
                rules = store_dep.list_schedule_rules(session.session_id)
        items = _merge_schedule_items(single_items, recurring_items)
        busy_slots = _items_to_all_busy_slots(items)
        fixed_conflicts = detect_input_conflicts(_items_to_fixed_slots(items))

        now_utc = clock()
        try:
            agent_req = AgentRequest(
                question=payload.question,
                timezone=prefs.timezone,
                reference_time=now_utc,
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

        if (
            payload.scope == "private"
            and payload.include_session_schedule
            and (orchestrator_provider is None or explicit_syncer)
        ):
            persisted_goals = store_dep.list_study_goals(session.session_id)
            goals_by_id = {g.goal_id: g for g in persisted_goals}
            for req_goal in payload.study_goals:
                goals_by_id[req_goal.goal_id] = req_goal
            try:
                await run_in_threadpool(
                    syncer.sync,
                    session_id=session.session_id,
                    items=items,
                    goals=list(goals_by_id.values()),
                    preferences=prefs,
                    now=now_utc,
                    rules=rules,
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        "Não foi possível sincronizar a agenda com a base documental; "
                        "nenhuma resposta foi inventada e nenhuma agenda foi alterada."
                    ),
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
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        "O assistente atingiu temporariamente o limite de consultas do "
                        "provedor de IA (HTTP 429). Aguarde alguns segundos e tente "
                        "novamente; nenhuma resposta foi inventada e nenhuma agenda foi alterada."
                    ),
                )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    raw_msg
                    or "Falha temporária no fluxo multiagente; nenhuma agenda foi alterada."
                ),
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
