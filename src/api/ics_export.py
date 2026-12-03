"""Exportação da agenda do Vezo em iCalendar (`.ics`, RFC 5545) — TASK-F4-06 (#70).

Gera um `VCALENDAR` somente-leitura a partir dos itens persistidos na sessão, para o
estudante importar no Google Agenda, Apple Calendar ou Outlook. Decisões:

- **Sem dependências novas:** serialização manual seguindo a RFC 5545 (CRLF, escape de
  TEXT, remoção de caracteres de controle ASCII e *line folding* em 75 octetos UTF-8).
- **Horários em UTC (`...Z`):** evita a necessidade de blocos `VTIMEZONE`; o cliente de
  calendário converte para o fuso local. O fuso IANA da sessão vai em `X-WR-TIMEZONE`.
- **UIDs estáveis (`<item_id>@vezo` e `sleep-YYYYMMDD@vezo`):** reimportar o arquivo
  atualiza os eventos em vez de duplicá-los na maioria dos clientes.
- **LGPD:** nenhum identificador de sessão, token ou dado interno vai para o arquivo —
  apenas título, horário, tipo e modalidade de cada compromisso.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from src.core.schemas import Interval

from .recurrence import expand_rules_in_horizon
from .schemas import ScheduleItemResponse, ScheduleRuleResponse
from .storage import RuleExceptionRecord

PRODID = "-//Vezo//Assistente de Rotina Universitaria//PT-BR"
UID_DOMAIN = "vezo"
MAX_LINE_OCTETS = 75
DEFAULT_RECURRING_EXPORT_DAYS = 90

# RFC 5545 §3.3.11 proíbe caracteres de controle ASCII (exceto TAB/LF/CR tratados no escape).
_DISALLOWED_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HEADER_SAFE_RE = re.compile(r"[\x00-\x1f\x7f]")

KIND_LABELS: dict[str, str] = {
    "class": "Aula",
    "work": "Trabalho",
    "commute": "Deslocamento",
    "study": "Estudo",
    "other": "Compromisso",
    "sleep": "Sono protegido",
}

MODALITY_LABELS: dict[str, str] = {
    "presencial": "Presencial",
    "remoto": "Remoto",
    "hibrido": "Híbrido",
}


def escape_text(value: str) -> str:
    """Escapa um valor TEXT conforme RFC 5545 §3.3.11 removendo controles proibidos."""
    cleaned = _DISALLOWED_CTRL_RE.sub("", value)
    return (
        cleaned.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _sanitize_header_token(value: str) -> str:
    """Remove caracteres de controle/CRLF de valores de propriedade estrutural."""
    return _HEADER_SAFE_RE.sub("", value)


def fold_line(line: str) -> str:
    """Dobra linhas com mais de 75 octetos (RFC 5545 §3.1) sem quebrar caracteres UTF-8."""
    if len(line.encode("utf-8")) <= MAX_LINE_OCTETS:
        return line
    parts: list[str] = []
    current = ""
    current_octets = 0
    limit = MAX_LINE_OCTETS
    for char in line:
        char_octets = len(char.encode("utf-8"))
        if current_octets + char_octets > limit:
            parts.append(current)
            current = ""
            current_octets = 0
            limit = MAX_LINE_OCTETS - 1  # linhas de continuação começam com 1 espaço
        current += char
        current_octets += char_octets
    parts.append(current)
    return "\r\n ".join(parts)


def format_utc(value: datetime) -> str:
    """Formata `datetime` com fuso como DATE-TIME UTC (`YYYYMMDDTHHMMSSZ`)."""
    if value.utcoffset() is None:
        raise ValueError("Horários exportados precisam de fuso explícito.")
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _parse_optional_utc(iso_text: str | None) -> str | None:
    if not iso_text:
        return None
    try:
        parsed = datetime.fromisoformat(iso_text)
    except ValueError:
        return None
    if parsed.utcoffset() is None:
        return None
    return format_utc(parsed)


def _describe_item(item: ScheduleItemResponse) -> str:
    kind = KIND_LABELS.get(item.kind, "Compromisso")
    modality = MODALITY_LABELS.get(item.modality, item.modality)
    nature = "Compromisso fixo" if item.fixed else "Bloco flexível sugerido pelo Vezo"
    return (
        f"Tipo: {kind} | Modalidade: {modality} | {nature}.\n"
        "Exportado do Vezo — alterações feitas aqui não voltam para o Vezo."
    )


def _event_lines(
    *,
    uid: str,
    stamp: str,
    start: datetime,
    end: datetime,
    summary: str,
    description: str,
    categories: str,
    transparent: bool = False,
    last_modified: str | None = None,
) -> list[str]:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{_sanitize_header_token(uid)}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{format_utc(start)}",
        f"DTEND:{format_utc(end)}",
        f"SUMMARY:{escape_text(summary)}",
        f"DESCRIPTION:{escape_text(description)}",
        f"CATEGORIES:{escape_text(categories)}",
        f"TRANSP:{'TRANSPARENT' if transparent else 'OPAQUE'}",
        "STATUS:CONFIRMED",
    ]
    if last_modified is not None:
        lines.append(f"LAST-MODIFIED:{last_modified}")
    lines.append("END:VEVENT")
    return lines


def filter_items_in_horizon(
    items: Iterable[ScheduleItemResponse], horizon: Interval | None
) -> list[ScheduleItemResponse]:
    """Mantém itens que se sobrepõem ao horizonte (ou todos, se não houver horizonte)."""
    ordered = sorted(items, key=lambda it: (it.start.timestamp(), it.item_id))
    if horizon is None:
        return ordered
    h_start, h_end = horizon.start.timestamp(), horizon.end.timestamp()
    return [
        it
        for it in ordered
        if it.start.timestamp() < h_end and it.end.timestamp() > h_start
    ]


def default_recurring_export_horizon(
    now: datetime,
    timezone_name: str,
    *,
    days: int = DEFAULT_RECURRING_EXPORT_DAYS,
) -> Interval:
    """Horizonte padrão de expansão de regras recorrentes no `.ics` (próximos 90 dias)."""
    zone = ZoneInfo(timezone_name)
    today = now.astimezone(zone).date()
    return Interval(
        start=datetime.combine(today, time(0, 0), zone),
        end=datetime.combine(today + timedelta(days=days + 1), time(0, 0), zone),
    )


def build_calendar(
    items: Sequence[ScheduleItemResponse],
    *,
    timezone_name: str,
    now: datetime,
    sleep_slots: Sequence[Interval] = (),
    calendar_name: str = "Vezo — Minha rotina",
    rules: Sequence[ScheduleRuleResponse] = (),
    rule_exceptions: Sequence[RuleExceptionRecord] = (),
    horizon: Interval | None = None,
) -> str:
    """Monta o conteúdo `.ics` completo (CRLF) a partir dos itens e regras da agenda."""
    stamp = format_utc(now)
    safe_tz = _sanitize_header_token(timezone_name)
    zone = ZoneInfo(safe_tz)

    all_items: list[ScheduleItemResponse] = list(items)
    if rules:
        exp_horizon = horizon or default_recurring_export_horizon(now, safe_tz)
        expanded = expand_rules_in_horizon(rules, rule_exceptions, exp_horizon, safe_tz)
        seen_ids = {it.item_id for it in all_items}
        for occ in expanded:
            if occ.item_id not in seen_ids:
                all_items.append(occ)
                seen_ids.add(occ.item_id)
        all_items.sort(key=lambda it: (it.start.timestamp(), it.item_id))

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_text(calendar_name)}",
        f"X-WR-TIMEZONE:{safe_tz}",
    ]
    for item in all_items:
        lines.extend(
            _event_lines(
                uid=f"{item.item_id}@{UID_DOMAIN}",
                stamp=stamp,
                start=item.start,
                end=item.end,
                summary=item.label,
                description=_describe_item(item),
                categories=KIND_LABELS.get(item.kind, "Compromisso"),
                transparent=item.allow_overlap,
                last_modified=_parse_optional_utc(item.updated_at),
            )
        )
    for sleep in sleep_slots:
        local_day = sleep.start.astimezone(zone).strftime("%Y%m%d")
        lines.extend(
            _event_lines(
                uid=f"sleep-{local_day}@{UID_DOMAIN}",
                stamp=stamp,
                start=sleep.start,
                end=sleep.end,
                summary="Sono protegido",
                description=(
                    "Janela de sono protegida pelo Vezo: nenhum bloco de estudo é "
                    "alocado aqui."
                ),
                categories=KIND_LABELS["sleep"],
            )
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_line(line) for line in lines) + "\r\n"
