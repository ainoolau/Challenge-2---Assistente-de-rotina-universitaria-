"""Testes da exportação iCalendar (.ics) da agenda — TASK-F4-06 (#70).

Cobre o serializador RFC 5545 (escape, *folding*, CRLF, UTC) e a integração ponta a
ponta via API: sessão -> CRUD de agenda -> proposta confirmada -> `GET /schedule/export.ics`.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.ics_export import (
    MAX_LINE_OCTETS,
    build_calendar,
    escape_text,
    fold_line,
    format_utc,
)
from src.api.main import create_app
from src.api.schemas import ScheduleItemResponse

BRT = timezone(timedelta(hours=-3))
NOW = datetime(2026, 11, 17, 5, 0, tzinfo=BRT)


# ---------------------------------------------------------------------------
# Parser mínimo RFC 5545 (somente para validar o que exportamos)
# ---------------------------------------------------------------------------


def _unfold(raw: str) -> list[str]:
    assert "\r\n" in raw, "iCalendar exige quebras de linha CRLF"
    physical = raw.split("\r\n")
    assert physical[-1] == "", "arquivo deve terminar com CRLF"
    logical: list[str] = []
    for line in physical[:-1]:
        assert "\r" not in line and "\n" not in line
        assert len(line.encode("utf-8")) <= MAX_LINE_OCTETS, line
        if line.startswith(" "):
            logical[-1] += line[1:]
        else:
            logical.append(line)
    return logical


def _unescape(value: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(value):
        if value[i] == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            out.append("\n" if nxt in "nN" else nxt)
            i += 2
        else:
            out.append(value[i])
            i += 1
    return "".join(out)


def _parse_events(raw: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    lines = _unfold(raw)
    assert lines[0] == "BEGIN:VCALENDAR"
    assert lines[-1] == "END:VCALENDAR"
    calendar: dict[str, str] = {}
    events: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in lines[1:-1]:
        key, _, value = line.partition(":")
        if line == "BEGIN:VEVENT":
            assert current is None, "VEVENT aninhado"
            current = {}
        elif line == "END:VEVENT":
            assert current is not None
            events.append(current)
            current = None
        elif current is not None:
            current[key] = _unescape(value)
        else:
            calendar[key] = _unescape(value)
    assert current is None, "VEVENT sem END"
    return calendar, events


def _parse_utc(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# Serializador
# ---------------------------------------------------------------------------


def test_escape_text_follows_rfc5545():
    assert escape_text("a;b,c\\d\ne") == "a\\;b\\,c\\\\d\\ne"
    assert escape_text("linha\r\noutra") == "linha\\noutra"
    assert escape_text("ok\x00\x07\x1f\x7ftexto") == "oktexto"


def test_fold_line_respects_75_octets_without_breaking_utf8():
    line = "SUMMARY:" + "Revisão de Econometria — prova ação " * 6
    folded = fold_line(line)
    physical = folded.split("\r\n")
    assert len(physical) > 1
    assert all(len(p.encode("utf-8")) <= MAX_LINE_OCTETS for p in physical)
    assert all(p.startswith(" ") for p in physical[1:])
    assert physical[0] + "".join(p[1:] for p in physical[1:]) == line
    assert fold_line("SHORT:ok") == "SHORT:ok"


def test_format_utc_requires_timezone():
    assert format_utc(datetime(2026, 11, 18, 8, 0, tzinfo=BRT)) == "20261118T110000Z"
    with pytest.raises(ValueError):
        format_utc(datetime(2026, 11, 18, 8, 0))


def test_build_calendar_is_deterministic_and_minimal():
    item = ScheduleItemResponse(
        item_id="abc-123",
        start=datetime(2026, 11, 18, 19, 0, tzinfo=BRT),
        end=datetime(2026, 11, 18, 21, 0, tzinfo=BRT),
        label="Aula, Econometria; turma B",
        kind="class",
        fixed=True,
        modality="hibrido",
        created_at="2026-11-17T08:00:00+00:00",
        updated_at="2026-11-17T08:00:00+00:00",
    )
    first = build_calendar([item], timezone_name="America/Sao_Paulo", now=NOW)
    second = build_calendar([item], timezone_name="America/Sao_Paulo", now=NOW)
    assert first == second

    calendar, events = _parse_events(first)
    assert calendar["VERSION"] == "2.0"
    assert calendar["X-WR-TIMEZONE"] == "America/Sao_Paulo"
    assert len(events) == 1
    event = events[0]
    assert event["UID"] == "abc-123@vezo"
    assert event["SUMMARY"] == "Aula, Econometria; turma B"
    assert event["DTSTART"] == "20261118T220000Z"
    assert event["DTEND"] == "20261119T000000Z"
    assert event["CATEGORIES"] == "Aula"
    assert event["LAST-MODIFIED"] == "20261117T080000Z"
    assert event["TRANSP"] == "OPAQUE"
    assert "Híbrido" in event["DESCRIPTION"]
    assert "Compromisso fixo" in event["DESCRIPTION"]


# ---------------------------------------------------------------------------
# Integração via API (SQLite temporário, sem Qdrant/Groq)
# ---------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(db_path=tmp_path / "vezo_ics.db", now_provider=lambda: NOW)
    with TestClient(app) as test_client:
        yield test_client


def _new_session(client: TestClient) -> None:
    resp = client.post(
        "/sessions",
        json={
            "timezone": "America/Sao_Paulo",
            "sleep_start": "23:00:00",
            "sleep_end": "07:00:00",
            "consent_accepted": True,
        },
    )
    assert resp.status_code == 201


def _add_item(client: TestClient, **overrides) -> dict:
    body = {
        "start": "2026-11-18T19:00:00-03:00",
        "end": "2026-11-18T21:00:00-03:00",
        "label": "Aula de Econometria",
        "kind": "class",
        "fixed": True,
        "modality": "presencial",
    }
    body.update(overrides)
    resp = client.post("/schedule", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_export_requires_session(client: TestClient):
    assert client.get("/schedule/export.ics").status_code == 401


def test_export_empty_agenda_is_valid_calendar(client: TestClient):
    _new_session(client)
    resp = client.get("/schedule/export.ics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/calendar")
    assert "vezo-agenda.ics" in resp.headers["content-disposition"]
    assert resp.headers["cache-control"] == "no-store"
    _, events = _parse_events(resp.text)
    assert events == []


def test_export_roundtrip_matches_persisted_agenda(client: TestClient):
    _new_session(client)
    aula = _add_item(client, label="Aula, Econometria; sala 3 — ação")
    plantao = _add_item(
        client,
        start="2026-11-19T08:00:00-03:00",
        end="2026-11-19T12:00:00-03:00",
        label="Plantão no hospital",
        kind="work",
        modality="presencial",
    )

    resp = client.get("/schedule/export.ics")
    assert resp.status_code == 200
    calendar, events = _parse_events(resp.text)
    assert calendar["X-WR-TIMEZONE"] == "America/Sao_Paulo"
    by_uid = {e["UID"]: e for e in events}
    assert set(by_uid) == {f"{aula['item_id']}@vezo", f"{plantao['item_id']}@vezo"}

    for item in (aula, plantao):
        event = by_uid[f"{item['item_id']}@vezo"]
        assert event["SUMMARY"] == item["label"]
        assert _parse_utc(event["DTSTART"]) == datetime.fromisoformat(item["start"])
        assert _parse_utc(event["DTEND"]) == datetime.fromisoformat(item["end"])

    # LGPD: o arquivo não carrega identificadores de sessão nem tokens.
    session_id = client.get("/sessions/me").json()["session_id"]
    assert session_id not in resp.text
    assert "vezo_session" not in resp.text


def test_export_horizon_filter_and_validation(client: TestClient):
    _new_session(client)
    _add_item(client, label="Semana atual")
    _add_item(
        client,
        start="2026-12-02T19:00:00-03:00",
        end="2026-12-02T21:00:00-03:00",
        label="Semana seguinte",
    )
    resp = client.get(
        "/schedule/export.ics",
        params={
            "horizon_start": "2026-11-16T00:00:00-03:00",
            "horizon_end": "2026-11-23T00:00:00-03:00",
        },
    )
    assert resp.status_code == 200
    _, events = _parse_events(resp.text)
    assert [e["SUMMARY"] for e in events] == ["Semana atual"]

    only_start = client.get(
        "/schedule/export.ics", params={"horizon_start": "2026-11-16T00:00:00-03:00"}
    )
    assert only_start.status_code == 422

    too_long = client.get(
        "/schedule/export.ics",
        params={
            "horizon_start": "2026-01-01T00:00:00-03:00",
            "horizon_end": "2027-06-01T00:00:00-03:00",
        },
    )
    assert too_long.status_code == 422

    inverted = client.get(
        "/schedule/export.ics",
        params={
            "horizon_start": "2026-11-23T00:00:00-03:00",
            "horizon_end": "2026-11-16T00:00:00-03:00",
        },
    )
    assert inverted.status_code == 422


def test_export_include_sleep_uses_session_timezone(client: TestClient):
    _new_session(client)
    _add_item(client)
    horizon_start = datetime(2026, 11, 18, 0, 0, tzinfo=BRT)
    horizon_end = datetime(2026, 11, 20, 0, 0, tzinfo=BRT)
    resp = client.get(
        "/schedule/export.ics",
        params={
            "horizon_start": horizon_start.isoformat(),
            "horizon_end": horizon_end.isoformat(),
            "include_sleep": "true",
        },
    )
    assert resp.status_code == 200
    _, events = _parse_events(resp.text)
    sleep_events = [e for e in events if e["CATEGORIES"] == "Sono protegido"]
    # 17->18 (00h-07h no horizonte), 18->19 (23h-07h) e 19->20 (23h-00h): exatamente 3 noites.
    # Não deve vazar a noite 20->21 (fora do horizonte [18T00, 20T00)).
    assert len(sleep_events) == 3
    for event in sleep_events:
        start_utc = _parse_utc(event["DTSTART"])
        end_utc = _parse_utc(event["DTEND"])
        assert start_utc < horizon_end and horizon_start < end_utc
        local_start = start_utc.astimezone(BRT)
        assert local_start.time() == time(23, 0)
        assert event["UID"] == f"sleep-{local_start.strftime('%Y%m%d')}@vezo"

    # Sono nunca coincide com compromissos exportados.
    others = [e for e in events if e["CATEGORIES"] != "Sono protegido"]
    for sleep in sleep_events:
        for other in others:
            assert not (
                _parse_utc(sleep["DTSTART"]) < _parse_utc(other["DTEND"])
                and _parse_utc(other["DTSTART"]) < _parse_utc(sleep["DTEND"])
            )

    without_sleep = client.get("/schedule/export.ics")
    _, plain_events = _parse_events(without_sleep.text)
    assert all(e["CATEGORIES"] != "Sono protegido" for e in plain_events)


def test_export_include_sleep_validation_and_root_cors(client: TestClient):
    # Rota raiz GET / para healthcheck de plataformas Docker (ex.: HF Spaces)
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["status"] == "ok"

    _new_session(client)
    # Agenda vazia + include_sleep sem horizonte -> 422 explícito
    empty_sleep = client.get("/schedule/export.ics", params={"include_sleep": "true"})
    assert empty_sleep.status_code == 422

    # Horizonte naive (sem fuso) -> 422
    naive = client.get(
        "/schedule/export.ics",
        params={
            "horizon_start": "2026-11-18T08:00:00",
            "horizon_end": "2026-11-19T08:00:00",
        },
    )
    assert naive.status_code == 422

    # Agenda > 366 dias + include_sleep sem horizonte -> 422 explícito
    _add_item(client, label="Início")
    _add_item(
        client,
        start="2028-02-01T10:00:00-03:00",
        end="2028-02-01T11:00:00-03:00",
        label="Muito distante",
    )
    too_wide = client.get("/schedule/export.ics", params={"include_sleep": "true"})
    assert too_wide.status_code == 422

    # CORS expõe Content-Disposition para clientes fora do proxy same-origin
    cors_resp = client.get(
        "/schedule/export.ics",
        headers={"Origin": "http://localhost:3000"},
    )
    assert cors_resp.status_code == 200
    exposed = cors_resp.headers.get("access-control-expose-headers", "")
    assert "Content-Disposition" in exposed


def test_ensure_payload_indexes_registers_qdrant_cloud_fields():
    from qdrant_client import models

    from src.data_pipeline.ingestion import PAYLOAD_INDEX_FIELDS, ensure_payload_indexes

    calls: list[tuple[str, str, object]] = []

    class FakeQdrant:
        def create_payload_index(self, *, collection_name, field_name, field_schema):
            calls.append((collection_name, field_name, field_schema))

    ensure_payload_indexes(FakeQdrant(), "vezo_user_private")
    assert [c[1] for c in calls] == list(PAYLOAD_INDEX_FIELDS)
    assert all(c[0] == "vezo_user_private" for c in calls)
    assert all(c[2] == models.PayloadSchemaType.KEYWORD for c in calls)


def test_export_isolated_between_sessions(tmp_path: Path):
    app = create_app(db_path=tmp_path / "vezo_iso.db", now_provider=lambda: NOW)
    with TestClient(app) as alice, TestClient(app) as bob:
        _new_session(alice)
        _new_session(bob)
        _add_item(alice, label="Compromisso da Alice")
        _, bob_events = _parse_events(bob.get("/schedule/export.ics").text)
        _, alice_events = _parse_events(alice.get("/schedule/export.ics").text)
    assert bob_events == []
    assert [e["SUMMARY"] for e in alice_events] == ["Compromisso da Alice"]


def test_export_includes_confirmed_study_blocks(client: TestClient):
    """Fluxo completo: agenda -> otimização -> confirmação explícita -> exportação."""
    _new_session(client)
    _add_item(client)
    optimize = client.post(
        "/schedule/optimize",
        json={
            "horizon": {
                "start": "2026-11-18T08:00:00-03:00",
                "end": "2026-11-20T22:00:00-03:00",
            },
            "study_goals": [
                {
                    "goal_id": "econometria",
                    "title": "Revisar Econometria",
                    "duration_minutes": 60,
                    "deadline": "2026-11-20T22:00:00-03:00",
                    "priority": 3,
                }
            ],
        },
    )
    assert optimize.status_code == 200, optimize.text
    proposal = optimize.json()
    assert proposal["planning"]["proposed_blocks"], "motor deveria propor blocos"

    # Antes da confirmação, nada novo é exportado (requires_confirmation=True).
    _, before = _parse_events(client.get("/schedule/export.ics").text)
    assert len(before) == 1

    confirm = client.post(f"/schedule/proposals/{proposal['proposal_id']}/confirm")
    assert confirm.status_code == 200, confirm.text

    _, after = _parse_events(client.get("/schedule/export.ics").text)
    study = [e for e in after if e["CATEGORIES"] == "Estudo"]
    assert study
    assert all("Bloco flexível" in e["DESCRIPTION"] for e in study)
