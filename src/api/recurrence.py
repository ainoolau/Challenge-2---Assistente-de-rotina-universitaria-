"""Expansor determinístico puro de recorrência semanal (Fase 2).

Sem efeitos colaterais, sem banco de dados e sem LLM. Converte regras recorrentes
(`ScheduleRuleResponse`) + exceções (`skip` / `override`) em ocorrências concretas
(`ScheduleItemResponse`) com fuso IANA explícito (DST-safe) e IDs determinísticos
`rec:<rule_id>:<YYYY-MM-DD>:<entry_index>`.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from src.core.planning import expand_sleep_slots, overlaps
from src.core.schemas import Interval, ScheduleModality

from .schemas import (
    RecurrenceDayEntry,
    ScheduleItemKind,
    ScheduleItemResponse,
    ScheduleRuleResponse,
    WeekdayCode,
)
from .storage import RuleExceptionRecord

WEEKDAY_CODE_TO_PY: dict[WeekdayCode, int] = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}

PY_TO_WEEKDAY_CODE: dict[int, WeekdayCode] = {
    v: k for k, v in WEEKDAY_CODE_TO_PY.items()
}

WEEKDAY_PT_SHORT: dict[WeekdayCode, str] = {
    "mon": "Seg",
    "tue": "Ter",
    "wed": "Qua",
    "thu": "Qui",
    "fri": "Sex",
    "sat": "Sáb",
    "sun": "Dom",
}

# Semana real de referência (2026-01-05 é segunda-feira, weekday() == 0).
_REF_MONDAY = date(2026, 1, 5)


def make_recurring_item_id(rule_id: str, occurrence_date: str, entry_index: int) -> str:
    """Constrói o identificador determinístico `rec:<rule_id>:<YYYY-MM-DD>:<entry_index>`."""
    return f"rec:{rule_id}:{occurrence_date}:{entry_index}"


def parse_recurring_item_id(item_id: str) -> tuple[str, str, int] | None:
    """Interpreta IDs `rec:<rule_id>:<YYYY-MM-DD>:<entry_index>`; retorna None se avulso."""
    parts = item_id.split(":")
    if len(parts) != 4 or parts[0] != "rec":
        return None
    rule_id, occ_date, raw_index = parts[1], parts[2], parts[3]
    if not rule_id or len(occ_date) != 10 or not raw_index.isdigit():
        return None
    try:
        parsed_date = date.fromisoformat(occ_date)
    except ValueError:
        return None
    if parsed_date.isoformat() != occ_date:
        return None
    return rule_id, occ_date, int(raw_index)


def validate_rule_against_sleep(
    day_entries: Sequence[RecurrenceDayEntry],
    sleep_start: time,
    sleep_end: time,
    timezone: str,
) -> None:
    """Valida todas as entradas da regra contra a janela de sono protegido.

    Usa datas reais de referência com `ZoneInfo` e `expand_sleep_slots` / `overlaps`.
    Levanta `ValueError` descritivo se qualquer entrada invadir o sono protegido.
    """
    zone = ZoneInfo(timezone)
    for entry in day_entries:
        ref_day = _REF_MONDAY + timedelta(days=WEEKDAY_CODE_TO_PY[entry.weekday])
        candidate = Interval(
            start=datetime.combine(ref_day, entry.start_time, zone),
            end=datetime.combine(ref_day, entry.end_time, zone),
        )
        effective = Interval(
            start=datetime.fromtimestamp(
                candidate.start.timestamp() - entry.buffer_before_minutes * 60, tz=zone
            ),
            end=datetime.fromtimestamp(
                candidate.end.timestamp() + entry.buffer_after_minutes * 60, tz=zone
            ),
        )
        sleep_slots = expand_sleep_slots(
            horizon=effective,
            timezone=timezone,
            sleep_start=sleep_start,
            sleep_end=sleep_end,
        )
        if any(overlaps(effective, sleep) for sleep in sleep_slots):
            day_label = WEEKDAY_PT_SHORT[entry.weekday]
            raise ValueError(
                f"Horário recorrente ({day_label} "
                f"{entry.start_time.strftime('%H:%M')}–{entry.end_time.strftime('%H:%M')}) "
                "ou seu deslocamento (ida/volta) invade a janela de sono protegido da sessão "
                f"({sleep_start.strftime('%H:%M')}–{sleep_end.strftime('%H:%M')} {timezone})."
            )


def _build_occurrence_item(
    *,
    rule: ScheduleRuleResponse,
    entry: RecurrenceDayEntry,
    entry_index: int,
    occ_day: date,
    zone: ZoneInfo,
    exception: RuleExceptionRecord | None,
) -> ScheduleItemResponse | None:
    if exception is not None and exception.action == "skip":
        return None

    occ_date = occ_day.isoformat()
    start_dt = datetime.combine(occ_day, entry.start_time, zone)
    end_dt = datetime.combine(occ_day, entry.end_time, zone)
    label = rule.label
    kind: ScheduleItemKind = rule.kind
    fixed = rule.fixed
    modality: ScheduleModality = entry.modality
    allow_overlap = rule.allow_overlap
    goal_id: str | None = None
    buf_before = entry.buffer_before_minutes
    buf_after = entry.buffer_after_minutes
    updated_at = rule.updated_at

    if exception is not None and exception.action == "override" and exception.override:
        ov: dict[str, Any] = exception.override
        if "start" in ov and ov["start"] is not None:
            start_dt = datetime.fromisoformat(str(ov["start"]))
        if "end" in ov and ov["end"] is not None:
            end_dt = datetime.fromisoformat(str(ov["end"]))
        if "label" in ov and ov["label"] is not None:
            label = str(ov["label"])
        if "kind" in ov and ov["kind"] is not None:
            kind = cast(ScheduleItemKind, ov["kind"])
        if "fixed" in ov and ov["fixed"] is not None:
            fixed = bool(ov["fixed"])
        if "modality" in ov and ov["modality"] is not None:
            modality = cast(ScheduleModality, ov["modality"])
        if "allow_overlap" in ov and ov["allow_overlap"] is not None:
            allow_overlap = bool(ov["allow_overlap"])
        if "goal_id" in ov:
            goal_id = str(ov["goal_id"]) if ov["goal_id"] is not None else None
        if "buffer_before_minutes" in ov and ov["buffer_before_minutes"] is not None:
            buf_before = int(ov["buffer_before_minutes"])
        if "buffer_after_minutes" in ov and ov["buffer_after_minutes"] is not None:
            buf_after = int(ov["buffer_after_minutes"])
        updated_at = exception.created_at

    if end_dt.timestamp() <= start_dt.timestamp():
        return None

    return ScheduleItemResponse(
        item_id=make_recurring_item_id(rule.rule_id, occ_date, entry_index),
        start=start_dt,
        end=end_dt,
        label=label,
        kind=kind,
        fixed=fixed,
        modality=modality,
        allow_overlap=allow_overlap,
        goal_id=goal_id,
        buffer_before_minutes=buf_before,
        buffer_after_minutes=buf_after,
        created_at=rule.created_at,
        updated_at=updated_at,
        rule_id=rule.rule_id,
        is_recurring=True,
        occurrence_date=occ_date,
    )


def resolve_recurring_occurrence(
    rule: ScheduleRuleResponse,
    exceptions: Sequence[RuleExceptionRecord],
    occurrence_date: str,
    entry_index: int,
    timezone: str,
) -> ScheduleItemResponse | None:
    """Resolve uma ocorrência específica de uma regra (retorna None se inválida ou pulada)."""
    if entry_index < 0 or entry_index >= len(rule.day_entries):
        return None
    try:
        occ_day = date.fromisoformat(occurrence_date)
    except ValueError:
        return None
    if occ_day < rule.start_date:
        return None
    if rule.until_date is not None and occ_day > rule.until_date:
        return None

    entry = rule.day_entries[entry_index]
    if WEEKDAY_CODE_TO_PY[entry.weekday] != occ_day.weekday():
        return None

    matched_exc = next(
        (
            exc
            for exc in exceptions
            if exc.rule_id == rule.rule_id
            and exc.occurrence_date == occurrence_date
            and exc.entry_index == entry_index
        ),
        None,
    )
    return _build_occurrence_item(
        rule=rule,
        entry=entry,
        entry_index=entry_index,
        occ_day=occ_day,
        zone=ZoneInfo(timezone),
        exception=matched_exc,
    )


def expand_rules_in_horizon(
    rules: Sequence[ScheduleRuleResponse],
    exceptions: Sequence[RuleExceptionRecord],
    horizon: Interval,
    timezone: str,
) -> list[ScheduleItemResponse]:
    """Expande regras recorrentes dia a dia no horizonte com exceções `skip`/`override`."""
    if not rules:
        return []

    zone = ZoneInfo(timezone)
    h_start = horizon.start.timestamp()
    h_end = horizon.end.timestamp()

    # Margem de +/- 1 dia para cobrir fusos distintos e overrides na fronteira do horizonte.
    scan_start = horizon.start.astimezone(zone).date() - timedelta(days=1)
    scan_end = horizon.end.astimezone(zone).date() + timedelta(days=1)

    exc_map: dict[tuple[str, str, int], RuleExceptionRecord] = {
        (exc.rule_id, exc.occurrence_date, exc.entry_index): exc for exc in exceptions
    }

    expanded: list[ScheduleItemResponse] = []
    for rule in rules:
        eff_start = max(scan_start, rule.start_date)
        eff_end = (
            min(scan_end, rule.until_date) if rule.until_date is not None else scan_end
        )
        if eff_start > eff_end:
            continue

        entries_by_wd: dict[int, list[tuple[int, RecurrenceDayEntry]]] = {}
        for idx, entry in enumerate(rule.day_entries):
            entries_by_wd.setdefault(WEEKDAY_CODE_TO_PY[entry.weekday], []).append(
                (idx, entry)
            )

        day = eff_start
        while day <= eff_end:
            day_entries = entries_by_wd.get(day.weekday())
            if day_entries:
                occ_date = day.isoformat()
                for idx, entry in day_entries:
                    exc = exc_map.get((rule.rule_id, occ_date, idx))
                    item = _build_occurrence_item(
                        rule=rule,
                        entry=entry,
                        entry_index=idx,
                        occ_day=day,
                        zone=zone,
                        exception=exc,
                    )
                    if item is None:
                        continue
                    if (
                        item.start.timestamp() < h_end
                        and item.end.timestamp() > h_start
                    ):
                        expanded.append(item)
            day += timedelta(days=1)

    expanded.sort(key=lambda i: (i.start.timestamp(), i.end.timestamp(), i.item_id))
    return expanded
