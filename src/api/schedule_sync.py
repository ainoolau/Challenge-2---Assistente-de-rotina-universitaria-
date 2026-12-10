"""Espelho automático da Agenda (SQLite) no Qdrant privado (vezo_user_private).

Mantém um documento virtual `minha_agenda_vezo.txt` por sessão na coleção privada,
permitindo que buscas RAG em `Meus Documentos` cruzem compromissos/metas cadastrados
na Agenda com PDFs, imagens (OCR) e áudios (Whisper) enviados pelo estudante.

Invariantes garantidas:
- Nunca escreve na coleção institucional (`rotina_estudante_multimodal`).
- Remove pontos antigos quando a agenda fica vazia ou muda (zero dados fantasma).
- Cache por fingerprint `(conteúdo + data civil)` evita reindexação redundante.
- Fecha o cliente Qdrant em bloco `finally` antes de abrir o retriever (evita lock local).
"""

from __future__ import annotations

import hashlib
import tempfile
import threading
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from src.core.schemas import StudyGoal

from .recurrence import WEEKDAY_PT_SHORT
from .schemas import ScheduleItemResponse, ScheduleRuleResponse, SessionPreferences

SCHEDULE_MIRROR_SOURCE = "minha_agenda_vezo.txt"
PRIVATE_COLLECTION = "vezo_user_private"
HISTORY_WINDOW_DAYS = 90
MAX_HISTORY_ITEMS = 60

_WEEKDAY_PT = (
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
)

_KIND_PT = {
    "class": "Aula",
    "work": "Trabalho",
    "commute": "Deslocamento",
    "study": "Estudo",
    "sleep": "Sono",
    "other": "Outro",
}

_MODALITY_PT = {
    "presencial": "Presencial",
    "remoto": "Remoto",
    "hibrido": "Híbrido",
}

_PRIORITY_PT = {
    1: "muito baixa",
    2: "baixa",
    3: "média",
    4: "alta",
    5: "crítica",
}


def format_weekday_pt(dt: datetime) -> str:
    return _WEEKDAY_PT[dt.weekday()]


def build_schedule_mirror_markdown(
    *,
    items: Sequence[ScheduleItemResponse],
    goals: Sequence[StudyGoal],
    preferences: SessionPreferences,
    now: datetime,
    rules: Sequence[ScheduleRuleResponse] = (),
) -> str:
    """Serializa a rotina atual da sessão em Markdown compacto para o chunker estrutural.

    Prioriza compromissos de hoje e dos próximos dias agrupados por atividade, mantendo
    cada bloco dentro do orçamento de tokens do MiniLM para que a agenda e outros
    documentos (áudios, imagens, PDFs) coexistam no Top-3 sem fragmentação.
    """
    tz = ZoneInfo(preferences.timezone)
    local_now = now.astimezone(tz)
    today_date = local_now.date()
    weekday = format_weekday_pt(local_now)
    date_br = local_now.strftime("%d/%m/%Y")

    sections: list[str] = [
        "# Minha Agenda e Rotina no Vezo",
        (
            f"- Hoje: {weekday}, {date_br} ({preferences.timezone}). "
            f"Sono protegido: {preferences.sleep_start.strftime('%H:%M')} às "
            f"{preferences.sleep_end.strftime('%H:%M')}."
        ),
    ]

    sorted_items = sorted(items, key=lambda item: (item.start, item.end, item.label))
    upcoming = [
        item for item in sorted_items if item.end.astimezone(tz).date() >= today_date
    ]
    history_cutoff = today_date - timedelta(days=HISTORY_WINDOW_DAYS)
    history = [
        item
        for item in reversed(sorted_items)
        if history_cutoff <= item.end.astimezone(tz).date() < today_date
    ][:MAX_HISTORY_ITEMS]

    def _group_by_activity(
        subset: Sequence[ScheduleItemResponse],
    ) -> dict[tuple[str, str, str, bool, int, int], list[ScheduleItemResponse]]:
        grouped: dict[
            tuple[str, str, str, bool, int, int], list[ScheduleItemResponse]
        ] = {}
        for item in subset:
            key = (
                item.label,
                item.kind,
                item.modality,
                item.fixed,
                item.buffer_before_minutes,
                item.buffer_after_minutes,
            )
            grouped.setdefault(key, []).append(item)
        return grouped

    def _format_slots(subset: Sequence[ScheduleItemResponse]) -> str:
        return "; ".join(
            (
                f"{format_weekday_pt(it.start.astimezone(tz))} "
                f"{it.start.astimezone(tz).strftime('%d/%m/%Y')} "
                f"{it.start.astimezone(tz).strftime('%H:%M')}–"
                f"{it.end.astimezone(tz).strftime('%H:%M')}"
            )
            for it in subset
        )

    if rules:
        sections.append("")
        sections.append("## Rotina Semanal Recorrente")
        sorted_rules = sorted(rules, key=lambda r: (r.label.casefold(), r.rule_id))
        for rule in sorted_rules:
            kind_label = _KIND_PT.get(rule.kind, rule.kind)
            fix_label = "Fixo" if rule.fixed else "Flexível"
            start_br = rule.start_date.strftime("%d/%m/%Y")
            if rule.until_date is not None:
                period_note = (
                    f", vigência {start_br} até {rule.until_date.strftime('%d/%m/%Y')}"
                )
            else:
                period_note = f", a partir de {start_br}"
            entry_parts: list[str] = []
            for entry in rule.day_entries:
                day_pt = WEEKDAY_PT_SHORT.get(entry.weekday, entry.weekday)
                mod_label = _MODALITY_PT.get(entry.modality, entry.modality)
                entry_buf_parts: list[str] = []
                if entry.buffer_before_minutes > 0:
                    entry_buf_parts.append(f"ida {entry.buffer_before_minutes} min")
                if entry.buffer_after_minutes > 0:
                    entry_buf_parts.append(f"volta {entry.buffer_after_minutes} min")
                extra = f", {' / '.join(entry_buf_parts)}" if entry_buf_parts else ""
                entry_parts.append(
                    f"{day_pt} {entry.start_time.strftime('%H:%M')}–"
                    f"{entry.end_time.strftime('%H:%M')} ({mod_label}{extra})"
                )
            sections.append(
                f"- {rule.label} ({kind_label}, {fix_label}{period_note}): "
                f"{'; '.join(entry_parts)}."
            )

    if upcoming:
        sections.append("")
        sections.append(
            f"## Próximos Compromissos da Agenda (a partir de {weekday}, {date_br})"
        )
        for (
            label,
            kind,
            modality,
            fixed,
            buf_before,
            buf_after,
        ), group_items in _group_by_activity(upcoming).items():
            kind_label = _KIND_PT.get(kind, kind)
            mod_label = _MODALITY_PT.get(modality, modality)
            fix_label = "Fixo" if fixed else "Flexível"
            buf_parts: list[str] = []
            if buf_before > 0:
                buf_parts.append(f"ida {buf_before} min")
            if buf_after > 0:
                buf_parts.append(f"volta {buf_after} min")
            buf_note = f", deslocamento {' / '.join(buf_parts)}" if buf_parts else ""
            sections.append(f"### {label}")
            sections.append(
                f"- {label} ({kind_label}, {mod_label}, {fix_label}{buf_note}): "
                f"{_format_slots(group_items)}."
            )
    elif not history and not rules:
        sections.append("")
        sections.append("## Compromissos da Agenda")
        sections.append("- Nenhum compromisso cadastrado na agenda até o momento.")

    if history:
        sections.append("")
        sections.append(
            f"## Histórico de Compromissos Realizados (dias anteriores a {date_br})"
        )
        for (
            label,
            kind,
            modality,
            _fixed,
            _buf_before,
            _buf_after,
        ), group_items in _group_by_activity(history).items():
            kind_label = _KIND_PT.get(kind, kind)
            mod_label = _MODALITY_PT.get(modality, modality)
            sections.append(
                f"- {label} ({kind_label}, {mod_label}) — Realizado em: "
                f"{_format_slots(group_items)}."
            )

    sorted_goals = sorted(goals, key=lambda g: (g.deadline, -g.priority, g.goal_id))
    if sorted_goals:
        sections.append("")
        sections.append("## Metas e Demandas de Estudo")
        for goal in sorted_goals:
            local_deadline = goal.deadline.astimezone(tz)
            prio = _PRIORITY_PT.get(goal.priority, str(goal.priority))
            hours = goal.duration_minutes / 60
            dur_str = (
                f"{int(hours)}h ({goal.duration_minutes} min)"
                if goal.duration_minutes % 60 == 0
                else f"{goal.duration_minutes} min"
            )
            sections.append(
                f"- Meta '{goal.title}': duração {dur_str}, prioridade {prio}, "
                f"prazo {format_weekday_pt(local_deadline)} {local_deadline.strftime('%d/%m/%Y %H:%M')}."
            )

    return "\n".join(sections).strip() + "\n"


def delete_schedule_mirror_from_qdrant(
    client: Any,
    session_id: str,
    *,
    collection_name: str = PRIVATE_COLLECTION,
) -> int:
    """Remove pontos do espelho da agenda da sessão no Qdrant (retorna total removido)."""
    from qdrant_client import models

    if not client.collection_exists(collection_name):
        return 0

    from src.data_pipeline.ingestion import ensure_payload_indexes

    ensure_payload_indexes(client, collection_name)

    scroll_filter = models.Filter(
        must=[
            models.FieldCondition(
                key="user_id", match=models.MatchValue(value=session_id)
            ),
            models.FieldCondition(
                key="source", match=models.MatchValue(value=SCHEDULE_MIRROR_SOURCE)
            ),
        ]
    )
    point_ids: list[int | str | UUID] = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection_name,
            scroll_filter=scroll_filter,
            limit=256,
            offset=offset,
            with_payload=False,
            with_vectors=False,
        )
        point_ids.extend(str(p.id) for p in points)
        if offset is None:
            break

    if point_ids:
        client.delete(
            collection_name=collection_name,
            points_selector=models.PointIdsList(points=point_ids),
            wait=True,
        )
    return len(point_ids)


class ScheduleMirrorSyncer:
    """Sincroniza o espelho `minha_agenda_vezo.txt` por sessão sob demanda com cache seguro."""

    def __init__(
        self,
        *,
        client_factory: Callable[..., Any] | None = None,
        embedder_factory: Callable[[], Any] | None = None,
        collection_name: str = PRIVATE_COLLECTION,
    ) -> None:
        self._client_factory = client_factory
        self._embedder_factory = embedder_factory
        self._collection_name = collection_name
        self._fingerprints: dict[str, str] = {}
        self._lock = threading.Lock()

    def invalidate(self, session_id: str) -> None:
        with self._lock:
            self._fingerprints.pop(session_id, None)

    def sync(
        self,
        *,
        session_id: str,
        items: Sequence[ScheduleItemResponse],
        goals: Sequence[StudyGoal],
        preferences: SessionPreferences,
        now: datetime,
        rules: Sequence[ScheduleRuleResponse] = (),
    ) -> bool:
        """Sincroniza se houver mudança real. Retorna True se gravou/limpou no Qdrant."""
        has_content = bool(items or goals or rules)
        if not has_content:
            fingerprint = "EMPTY"
            markdown = ""
        else:
            markdown = build_schedule_mirror_markdown(
                items=items,
                goals=goals,
                preferences=preferences,
                now=now,
                rules=rules,
            )
            fingerprint = hashlib.sha256(markdown.encode("utf-8")).hexdigest()

        with self._lock:
            if self._fingerprints.get(session_id) == fingerprint:
                return False

        from src.data_pipeline.ingestion import ingest_files
        from src.data_pipeline.retrieval import get_client, load_embedder

        get_cli = self._client_factory or get_client
        get_emb = self._embedder_factory or load_embedder

        try:
            client = get_cli(create_if_missing=has_content)
        except FileNotFoundError:
            if not has_content:
                with self._lock:
                    self._fingerprints[session_id] = fingerprint
                return False
            raise
        try:
            if not has_content:
                delete_schedule_mirror_from_qdrant(
                    client, session_id, collection_name=self._collection_name
                )
            else:
                embedder = get_emb()
                with tempfile.TemporaryDirectory() as tmp_dir:
                    mirror_path = Path(tmp_dir) / SCHEDULE_MIRROR_SOURCE
                    mirror_path.write_text(markdown, encoding="utf-8")
                    summary = ingest_files(
                        [mirror_path],
                        collection_name=self._collection_name,
                        user_id=session_id,
                        corpus_scope="private",
                        target_collection_scope="private",
                        client=client,
                        embedder=embedder,
                    )
                    if summary.failed_files:
                        raise RuntimeError(
                            "Falha ao sincronizar espelho da agenda no Qdrant."
                        )
        finally:
            client.close()

        with self._lock:
            self._fingerprints[session_id] = fingerprint
        return True
