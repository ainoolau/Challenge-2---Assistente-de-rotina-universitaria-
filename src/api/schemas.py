"""Contratos Pydantic v2 (DTOs) da API FastAPI do Vezo."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from src.core.schemas import (
    Contract,
    Interval,
    PlanningProposal,
    ProposedBlock,
    RebalanceProposal,
    ScheduleModality,
    ScheduleSlot,
    StudyGoal,
)

ScheduleItemKind = Literal["sleep", "work", "class", "commute", "study", "other"]
WeekdayCode = Literal["sun", "mon", "tue", "wed", "thu", "fri", "sat"]


class HealthResponse(Contract):
    status: Literal["ok"] = "ok"
    version: str = "0.1.0"
    git_sha: str = "dev"
    db_ok: bool = True
    db_persistent: bool = False
    qdrant_configured: bool = False
    qdrant_ok: bool = False
    llm_configured: bool = False


MIN_SLEEP_MINUTES = 240
MAX_SLEEP_MINUTES = 840


def _compute_sleep_duration_minutes(sleep_start: time, sleep_end: time) -> int:
    start_min = sleep_start.hour * 60 + sleep_start.minute
    end_min = sleep_end.hour * 60 + sleep_end.minute
    return (end_min - start_min) % (24 * 60)


def _validate_sleep_window(sleep_start: time, sleep_end: time) -> None:
    if sleep_start == sleep_end:
        raise ValueError("Horários de sono devem ser diferentes")
    if any(t.tzinfo is not None for t in (sleep_start, sleep_end)):
        raise ValueError("Horários de sono usam o fuso da sessão")
    duration = _compute_sleep_duration_minutes(sleep_start, sleep_end)
    if duration < MIN_SLEEP_MINUTES:
        raise ValueError(
            "Configure pelo menos 4 horas de sono protegido para manter sua rotina segura."
        )
    if duration > MAX_SLEEP_MINUTES:
        raise ValueError(
            "Janela de sono acima de 14h parece invertida — verifique os horários de acordar e dormir."
        )


class SessionPreferences(Contract):
    timezone: str = "America/Sao_Paulo"
    sleep_start: time = time(22)
    sleep_end: time = time(6)
    buffer_minutes: int = Field(default=10, ge=0, le=120)
    max_block_minutes: int = Field(default=60, ge=15, le=240)
    min_block_minutes: int = Field(default=30, ge=1, le=60)
    consent_accepted: bool = False
    consent_timestamp: str | None = None

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Fuso IANA inválido") from exc
        return value

    @model_validator(mode="after")
    def valid_bounds(self) -> SessionPreferences:
        _validate_sleep_window(self.sleep_start, self.sleep_end)
        if self.min_block_minutes > self.max_block_minutes:
            raise ValueError("min_block_minutes não pode exceder max_block_minutes")
        return self


class SessionCreateRequest(Contract):
    timezone: str = "America/Sao_Paulo"
    sleep_start: time = time(22)
    sleep_end: time = time(6)
    buffer_minutes: int = Field(default=10, ge=0, le=120)
    max_block_minutes: int = Field(default=60, ge=15, le=240)
    min_block_minutes: int = Field(default=30, ge=1, le=60)
    consent_accepted: bool = False

    @field_validator("consent_accepted")
    @classmethod
    def consent_must_be_true(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError(
                "O consentimento explícito (LGPD) é obrigatório para iniciar uma sessão."
            )
        return value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Fuso IANA inválido") from exc
        return value

    @model_validator(mode="after")
    def valid_bounds(self) -> SessionCreateRequest:
        _validate_sleep_window(self.sleep_start, self.sleep_end)
        if self.min_block_minutes > self.max_block_minutes:
            raise ValueError("min_block_minutes não pode exceder max_block_minutes")
        return self


class PreferencesUpdateRequest(Contract):
    timezone: str | None = None
    sleep_start: time | None = None
    sleep_end: time | None = None
    buffer_minutes: int | None = Field(default=None, ge=0, le=120)
    max_block_minutes: int | None = Field(default=None, ge=15, le=240)
    min_block_minutes: int | None = Field(default=None, ge=1, le=60)
    consent_accepted: bool | None = None

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Fuso IANA inválido") from exc
        return value


class SessionResponse(Contract):
    session_id: str
    session_token: str | None = None
    schedule_version: int = Field(ge=1)
    preferences: SessionPreferences
    created_at: str
    auth_note: str = (
        "Sessão de MVP com token opaco (cookie HttpOnly / X-Session-Token); "
        "não substitui autenticação completa de produção."
    )


class SessionRevokeResponse(Contract):
    status: Literal["revoked"] = "revoked"
    session_deleted: bool = True
    qdrant_points_deleted: int = Field(default=0, ge=0)
    message: str


class PairingCodeResponse(Contract):
    code: str = Field(min_length=14, max_length=14)
    expires_at: str
    expires_in_seconds: int = Field(ge=1)
    pair_path: str


class SessionLinkRequest(Contract):
    code: str = Field(min_length=4, max_length=64)
    device_label: str | None = Field(default=None, max_length=80)


class SessionDeviceInfo(Contract):
    device_id: str
    device_label: str
    created_at: str
    last_used_at: str
    is_current: bool


class SessionDevicesResponse(Contract):
    devices: list[SessionDeviceInfo] = Field(default_factory=list)
    total: int = Field(ge=0)


class SessionLogoutResponse(Contract):
    status: Literal["logged_out"] = "logged_out"
    message: str


class SessionRevokeOthersResponse(Contract):
    revoked_count: int = Field(ge=0)
    remaining_devices: int = Field(ge=0)


class ScheduleItemCreate(Interval):
    label: str = Field(min_length=1, max_length=200)
    kind: ScheduleItemKind = "other"
    fixed: bool = True
    modality: ScheduleModality = "presencial"
    allow_overlap: bool = False
    goal_id: str | None = Field(default=None, max_length=100)
    buffer_before_minutes: int = Field(default=0, ge=0, le=180)
    buffer_after_minutes: int = Field(default=0, ge=0, le=180)


class ScheduleItemUpdate(Contract):
    start: datetime | None = None
    end: datetime | None = None
    label: str | None = Field(default=None, min_length=1, max_length=200)
    kind: ScheduleItemKind | None = None
    fixed: bool | None = None
    modality: ScheduleModality | None = None
    allow_overlap: bool | None = None
    goal_id: str | None = Field(default=None, max_length=100)
    buffer_before_minutes: int | None = Field(default=None, ge=0, le=180)
    buffer_after_minutes: int | None = Field(default=None, ge=0, le=180)


class ScheduleItemResponse(Interval):
    item_id: str
    label: str
    kind: ScheduleItemKind
    fixed: bool
    modality: ScheduleModality = "presencial"
    allow_overlap: bool = False
    goal_id: str | None = None
    buffer_before_minutes: int = 0
    buffer_after_minutes: int = 0
    created_at: str
    updated_at: str
    rule_id: str | None = None
    is_recurring: bool = False
    occurrence_date: str | None = None


def _validate_unique_day_entries(
    entries: list[RecurrenceDayEntry],
) -> list[RecurrenceDayEntry]:
    seen: set[tuple[WeekdayCode, time, time]] = set()
    for entry in entries:
        key = (entry.weekday, entry.start_time, entry.end_time)
        if key in seen:
            raise ValueError(
                "Não são permitidas entradas idênticas duplicadas no mesmo dia e horário."
            )
        seen.add(key)
    return entries


class RecurrenceDayEntry(Contract):
    weekday: WeekdayCode
    start_time: time
    end_time: time
    modality: ScheduleModality = "presencial"
    buffer_before_minutes: int = Field(default=0, ge=0, le=180)
    buffer_after_minutes: int = Field(default=0, ge=0, le=180)

    @model_validator(mode="after")
    def valid_times(self) -> RecurrenceDayEntry:
        if self.start_time.tzinfo is not None or self.end_time.tzinfo is not None:
            raise ValueError("Horários de recorrência devem ser locais (sem fuso).")
        if self.end_time <= self.start_time:
            raise ValueError("end_time deve ser posterior a start_time.")
        return self


class ScheduleRuleCreate(Contract):
    label: str = Field(min_length=1, max_length=200)
    kind: ScheduleItemKind = "other"
    fixed: bool = True
    allow_overlap: bool = False
    start_date: date | None = None
    until_date: date | None = None
    day_entries: list[RecurrenceDayEntry] = Field(min_length=1, max_length=21)

    @field_validator("day_entries")
    @classmethod
    def unique_entries(
        cls, value: list[RecurrenceDayEntry]
    ) -> list[RecurrenceDayEntry]:
        return _validate_unique_day_entries(value)

    @model_validator(mode="after")
    def valid_date_bounds(self) -> ScheduleRuleCreate:
        if (
            self.start_date is not None
            and self.until_date is not None
            and self.until_date < self.start_date
        ):
            raise ValueError("until_date deve ser igual ou posterior a start_date.")
        return self


class ScheduleRuleUpdate(Contract):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    kind: ScheduleItemKind | None = None
    fixed: bool | None = None
    allow_overlap: bool | None = None
    start_date: date | None = None
    until_date: date | None = None
    day_entries: list[RecurrenceDayEntry] | None = Field(
        default=None, min_length=1, max_length=21
    )
    clear_until_date: bool = False

    @field_validator("day_entries")
    @classmethod
    def unique_entries(
        cls, value: list[RecurrenceDayEntry] | None
    ) -> list[RecurrenceDayEntry] | None:
        if value is None:
            return None
        return _validate_unique_day_entries(value)


class ScheduleRuleResponse(Contract):
    rule_id: str
    label: str
    kind: ScheduleItemKind
    fixed: bool
    allow_overlap: bool = False
    start_date: date
    until_date: date | None = None
    day_entries: list[RecurrenceDayEntry]
    created_at: str
    updated_at: str


class ScheduleRuleListResponse(Contract):
    rules: list[ScheduleRuleResponse] = Field(default_factory=list)
    schedule_version: int = Field(ge=1)


class ScheduleListResponse(Contract):
    schedule_version: int = Field(ge=1)
    preferences: SessionPreferences
    items: list[ScheduleItemResponse] = Field(default_factory=list)
    rules: list[ScheduleRuleResponse] = Field(default_factory=list)
    input_conflicts: list[str] = Field(default_factory=list)
    free_windows: list[Interval] = Field(default_factory=list)


class OptimizeScheduleRequest(Contract):
    horizon: Interval
    study_goals: list[StudyGoal] = Field(min_length=1, max_length=50)
    excluded_dates: list[str] = Field(default_factory=list, max_length=14)
    spread_across_days: bool = False
    buffer_minutes: int | None = Field(default=None, ge=0, le=120)
    max_block_minutes: int | None = Field(default=None, ge=15, le=240)
    min_block_minutes: int | None = Field(default=None, ge=1, le=60)

    @field_validator("excluded_dates")
    @classmethod
    def valid_excluded_dates(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            try:
                parsed = datetime.strptime(raw.strip(), "%Y-%m-%d").date().isoformat()
            except ValueError as exc:
                raise ValueError(
                    "Datas excluídas devem estar no formato YYYY-MM-DD."
                ) from exc
            if parsed not in cleaned:
                cleaned.append(parsed)
        return cleaned


class ReallocateScheduleRequest(Contract):
    horizon: Interval
    disruptions: list[ScheduleSlot] = Field(default_factory=list, max_length=100)
    study_goals: list[StudyGoal] = Field(default_factory=list, max_length=50)
    disruption_note: str | None = Field(default=None, max_length=500)
    buffer_minutes: int | None = Field(default=None, ge=0, le=120)
    max_block_minutes: int | None = Field(default=None, ge=15, le=240)
    min_block_minutes: int | None = Field(default=None, ge=1, le=60)


class ScheduleProposalResponse(Contract):
    proposal_id: str
    proposal_type: Literal["optimize", "reallocate", "chat"]
    status: Literal["pending", "confirmed", "rejected"]
    base_version: int = Field(ge=1)
    requires_confirmation: Literal[True] = True
    planning: PlanningProposal | None = None
    rebalance: RebalanceProposal | None = None
    input_conflicts: list[str] = Field(default_factory=list)
    created_at: str


class ProposalActionResponse(Contract):
    proposal_id: str
    status: Literal["confirmed", "rejected"]
    schedule_version: int = Field(ge=1)
    applied_blocks: list[ProposedBlock] = Field(default_factory=list)
    items_count: int = Field(ge=0)
    message: str


class DocumentUploadResponse(Contract):
    filename: str
    chunks: int = Field(ge=0)
    unchanged: bool


class DocumentItem(Contract):
    filename: str
    created_at: str | None = None


class DocumentDeleteResponse(Contract):
    filename: str
    deleted_points: int = Field(default=0, ge=0)
    message: str


ScheduleImportAction = Literal["add", "update", "remove"]


class ScheduleImportExtractRequest(Contract):
    filename: str = Field(min_length=1, max_length=255)
    user_instruction: str | None = Field(default=None, max_length=600)


class ScheduleImportFromMessageRequest(Contract):
    message: str = Field(min_length=5, max_length=2000)
    filename: str | None = Field(default=None, max_length=255)


class ScheduleImportOperationResponse(Contract):
    op_id: str
    action: ScheduleImportAction
    reason: str = Field(min_length=1, max_length=400)
    target_item_id: str | None = None
    target_label: str | None = None
    previous_summary: str | None = None
    item: ScheduleItemCreate | None = None


class ScheduleImportProposalResponse(Contract):
    proposal_id: str | None = None
    filename: str
    status: Literal["pending", "empty"] = "pending"
    base_version: int = Field(ge=1)
    requires_confirmation: Literal[True] = True
    summary: str
    operations: list[ScheduleImportOperationResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: str | None = None


class ScheduleImportActionResponse(Contract):
    proposal_id: str
    status: Literal["confirmed", "rejected"]
    schedule_version: int = Field(ge=1)
    added_count: int = Field(default=0, ge=0)
    updated_count: int = Field(default=0, ge=0)
    removed_count: int = Field(default=0, ge=0)
    items_count: int = Field(ge=0)
    message: str


class ChatQueryRequest(Contract):
    scope: Literal["private", "demo"] = "demo"
    question: str = Field(min_length=5, max_length=4000)
    horizon: Interval | None = None
    study_goals: list[StudyGoal] = Field(default_factory=list, max_length=50)
    include_session_schedule: bool = True


class CitationItem(Contract):
    source_id: str
    source: str
    title: str | None = None
    page_or_time: str | None = None
    text: str
    score: float
    task_type: str | None = None


class ChatQueryResponse(Contract):
    run_id: str
    status: Literal["completed", "abstained", "error"]
    abstained: bool
    answer: str
    citations: list[CitationItem] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    input_conflicts: list[str] = Field(default_factory=list)
    planning: PlanningProposal | None = None
    proposal_id: str | None = None
    requires_confirmation: Literal[True] = True
    llm_calls: int = Field(default=0, ge=0)
    total_latency_ms: float = Field(default=0.0, ge=0.0)


class ChatHistoryMessage(Contract):
    message_id: str
    role: Literal["user", "assistant"]
    content: str
    abstained: bool | None = None
    proposal_id: str | None = None
    citations: list[CitationItem] = Field(default_factory=list)
    created_at: str
