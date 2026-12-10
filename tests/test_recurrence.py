"""Testes da Fase 2: recorrência semanal real, horários/modalidades flexíveis por dia,
exceções (skip/override), proteção de sono/fixos, otimização, `.ics` e `schedule_sync`."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from src.api.ics_export import build_calendar
from src.api.main import create_app
from src.api.recurrence import (
    WEEKDAY_CODE_TO_PY,
    expand_rules_in_horizon,
    make_recurring_item_id,
    parse_recurring_item_id,
    validate_rule_against_sleep,
)
from src.api.schedule_sync import (
    PRIVATE_COLLECTION,
    SCHEDULE_MIRROR_SOURCE,
    ScheduleMirrorSyncer,
    build_schedule_mirror_markdown,
)
from src.api.schemas import (
    RecurrenceDayEntry,
    ScheduleRuleResponse,
    SessionPreferences,
)
from src.core.planning import overlaps
from src.core.schemas import Interval

BRT = timezone(timedelta(hours=-3))
# 2026-11-16 é segunda-feira (weekday == 0)
NOW_MONDAY = datetime(2026, 11, 16, 7, 0, tzinfo=BRT)


class _Vec(list):
    def tolist(self) -> list[float]:
        return list(self)


class _FakeEmbedder:
    class _Tokenizer:
        def encode(self, text: str, add_special_tokens: bool = True) -> list[int]:
            return list(range(len(text.split()) + (2 if add_special_tokens else 0)))

    tokenizer = _Tokenizer()

    def _vec(self, _text: str) -> _Vec:
        vec = [0.0] * 384
        vec[0] = 1.0
        return _Vec(vec)

    def encode(self, sentences: str | list[str], **_kwargs: Any) -> Any:
        if isinstance(sentences, str):
            return self._vec(sentences)
        return [self._vec(s) for s in sentences]


@pytest.fixture
def api_client(tmp_path: Path):
    db_file = tmp_path / "vezo_recurrence.db"
    app = create_app(
        db_path=db_file,
        now_provider=lambda: NOW_MONDAY,
    )
    with TestClient(app) as client:
        yield client, db_file


def _create_session(client: TestClient, **body: Any) -> dict[str, Any]:
    payload = {
        "consent_accepted": True,
        "timezone": "America/Sao_Paulo",
        "sleep_start": "22:00:00",
        "sleep_end": "06:00:00",
        "buffer_minutes": 10,
        **body,
    }
    resp = client.post("/sessions", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# 1. Testes unitários puros do expansor (`src/api/recurrence.py`)
# ---------------------------------------------------------------------------


def test_parse_recurring_item_id_valid_and_invalid():
    rec_id = make_recurring_item_id("rul-abc123def456", "2026-11-17", 2)
    assert rec_id == "rec:rul-abc123def456:2026-11-17:2"
    assert parse_recurring_item_id(rec_id) == ("rul-abc123def456", "2026-11-17", 2)
    assert parse_recurring_item_id("itm-1234567890ab") is None
    assert parse_recurring_item_id("rec::2026-11-17:0") is None
    assert parse_recurring_item_id("rec:rul-1:2026-13-40:0") is None
    assert parse_recurring_item_id("rec:rul-1:2026-11-17:-1") is None
    assert parse_recurring_item_id("rec:rul-1:2026-11-17") is None


def test_validate_rule_against_sleep_blocks_overlap():
    # Sono protegido 22:00-06:00
    valid_entries = [
        RecurrenceDayEntry(weekday="tue", start_time=time(16, 0), end_time=time(18, 0)),
        RecurrenceDayEntry(weekday="thu", start_time=time(16, 0), end_time=time(18, 0)),
    ]
    validate_rule_against_sleep(
        valid_entries, time(22, 0), time(6, 0), "America/Sao_Paulo"
    )

    late_entries = [
        RecurrenceDayEntry(
            weekday="mon", start_time=time(21, 30), end_time=time(22, 30)
        )
    ]
    with pytest.raises(ValueError, match="sono protegido"):
        validate_rule_against_sleep(
            late_entries, time(22, 0), time(6, 0), "America/Sao_Paulo"
        )

    early_entries = [
        RecurrenceDayEntry(weekday="wed", start_time=time(5, 30), end_time=time(7, 0))
    ]
    with pytest.raises(ValueError, match="sono protegido"):
        validate_rule_against_sleep(
            early_entries, time(22, 0), time(6, 0), "America/Sao_Paulo"
        )


def test_expand_rules_dst_and_bounds():
    # America/New_York faz transição de primavera em 2026-03-08 (UTC-5 -> UTC-4)
    rule = ScheduleRuleResponse(
        rule_id="rul-dst",
        label="Seminário Semanal",
        kind="class",
        fixed=True,
        allow_overlap=False,
        start_date=date(2026, 3, 2),
        until_date=date(2026, 3, 16),
        day_entries=[
            RecurrenceDayEntry(
                weekday="mon", start_time=time(10, 0), end_time=time(12, 0)
            )
        ],
        created_at="2026-03-01T00:00:00+00:00",
        updated_at="2026-03-01T00:00:00+00:00",
    )
    horizon = Interval(
        start=datetime(2026, 3, 1, 0, 0, tzinfo=UTC),
        end=datetime(2026, 3, 25, 0, 0, tzinfo=UTC),
    )
    items = expand_rules_in_horizon([rule], [], horizon, "America/New_York")
    # 3 segundas: 02/03 (-05:00), 09/03 (-04:00), 16/03 (-04:00)
    assert [it.occurrence_date for it in items] == [
        "2026-03-02",
        "2026-03-09",
        "2026-03-16",
    ]
    assert items[0].start.utcoffset() == timedelta(hours=-5)
    assert items[1].start.utcoffset() == timedelta(hours=-4)
    assert items[1].start.hour == 10 and items[1].end.hour == 12
    assert WEEKDAY_CODE_TO_PY["mon"] == 0


# ---------------------------------------------------------------------------
# 2. Regra semanal simples e flexível por dia via API
# ---------------------------------------------------------------------------


def test_weekly_simple_rule_expands_across_consecutive_weeks_and_month_view(api_client):
    client, _ = api_client
    _create_session(client)

    # Cria regra simples: Aula de Econometria Ter/Qui 16h–18h
    create_resp = client.post(
        "/schedule/rules",
        json={
            "label": "Aula de Econometria",
            "kind": "class",
            "fixed": True,
            "start_date": "2026-11-16",
            "day_entries": [
                {
                    "weekday": "tue",
                    "start_time": "16:00:00",
                    "end_time": "18:00:00",
                    "modality": "presencial",
                },
                {
                    "weekday": "thu",
                    "start_time": "16:00:00",
                    "end_time": "18:00:00",
                    "modality": "presencial",
                },
            ],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    rule = create_resp.json()
    rule_id = rule["rule_id"]
    assert rule["start_date"] == "2026-11-16"
    assert len(rule["day_entries"]) == 2

    # GET /schedule/rules lista a regra e schedule_version >= 2
    rules_list = client.get("/schedule/rules")
    assert rules_list.status_code == 200
    assert len(rules_list.json()["rules"]) == 1
    assert rules_list.json()["schedule_version"] >= 2

    # GET /schedule com horizonte de 21 dias (3 semanas consecutivas -> 6 ocorrências)
    sched_3w = client.get(
        "/schedule",
        params={
            "horizon_start": "2026-11-16T00:00:00-03:00",
            "horizon_end": "2026-12-07T00:00:00-03:00",
        },
    )
    assert sched_3w.status_code == 200, sched_3w.text
    data = sched_3w.json()
    assert len(data["rules"]) == 1
    # Horizonte > 14 dias não calcula free_windows (evita 422 do PlanningRequest)
    assert data["free_windows"] == []
    occ_dates = [it["occurrence_date"] for it in data["items"]]
    assert occ_dates == [
        "2026-11-17",  # Ter semana 1
        "2026-11-19",  # Qui semana 1
        "2026-11-24",  # Ter semana 2
        "2026-11-26",  # Qui semana 2
        "2026-12-01",  # Ter semana 3
        "2026-12-03",  # Qui semana 3
    ]
    for it in data["items"]:
        assert it["is_recurring"] is True
        assert it["rule_id"] == rule_id
        assert it["item_id"].startswith(f"rec:{rule_id}:")

    # Horizonte de 62 dias (Visão Mês) é aceito; > 62 dias retorna 422
    month_ok = client.get(
        "/schedule",
        params={
            "horizon_start": "2026-11-01T00:00:00-03:00",
            "horizon_end": "2027-01-01T00:00:00-03:00",
        },
    )
    assert month_ok.status_code == 200
    too_long = client.get(
        "/schedule",
        params={
            "horizon_start": "2026-11-01T00:00:00-03:00",
            "horizon_end": "2027-01-10T00:00:00-03:00",
        },
    )
    assert too_long.status_code == 422


def test_flexible_rule_per_day_modality_and_buffers(api_client):
    client, _ = api_client
    _create_session(client, buffer_minutes=15)

    # Residência: Seg/Qua 08-17 presencial + deslocamento 30/30, Sex 08-12 remoto sem deslocamento
    resp = client.post(
        "/schedule/rules",
        json={
            "label": "Residência IA",
            "kind": "work",
            "fixed": True,
            "start_date": "2026-11-16",
            "day_entries": [
                {
                    "weekday": "mon",
                    "start_time": "08:00:00",
                    "end_time": "17:00:00",
                    "modality": "presencial",
                    "buffer_before_minutes": 30,
                    "buffer_after_minutes": 30,
                },
                {
                    "weekday": "wed",
                    "start_time": "08:00:00",
                    "end_time": "17:00:00",
                    "modality": "presencial",
                    "buffer_before_minutes": 30,
                    "buffer_after_minutes": 30,
                },
                {
                    "weekday": "fri",
                    "start_time": "08:00:00",
                    "end_time": "12:00:00",
                    "modality": "remoto",
                    "buffer_before_minutes": 0,
                    "buffer_after_minutes": 0,
                },
            ],
        },
    )
    assert resp.status_code == 201, resp.text

    # Semana 2 (2026-11-23 a 2026-11-30) com free_windows calculadas (<= 14 dias)
    sched = client.get(
        "/schedule",
        params={
            "horizon_start": "2026-11-23T00:00:00-03:00",
            "horizon_end": "2026-11-28T00:00:00-03:00",
        },
    )
    assert sched.status_code == 200, sched.text
    body = sched.json()
    by_date = {it["occurrence_date"]: it for it in body["items"]}
    assert set(by_date) == {"2026-11-23", "2026-11-25", "2026-11-27"}

    mon = by_date["2026-11-23"]
    assert mon["modality"] == "presencial"
    assert mon["buffer_before_minutes"] == 30
    assert mon["buffer_after_minutes"] == 30
    assert datetime.fromisoformat(mon["start"]).hour == 8
    assert datetime.fromisoformat(mon["end"]).hour == 17

    fri = by_date["2026-11-27"]
    assert fri["modality"] == "remoto"
    assert fri["buffer_before_minutes"] == 0
    assert fri["buffer_after_minutes"] == 0
    assert datetime.fromisoformat(fri["start"]).hour == 8
    assert datetime.fromisoformat(fri["end"]).hour == 12

    # Verifica free_windows: na Segunda (presencial com buffer 30min), janela da manhã acaba 07:30
    # e a da tarde começa 17:30; na Sexta (remoto sem buffer), janela começa exatamente 12:00!
    windows = [
        (datetime.fromisoformat(w["start"]), datetime.fromisoformat(w["end"]))
        for w in body["free_windows"]
    ]
    mon_evening = [
        w for w in windows if w[0].date() == date(2026, 11, 23) and w[0].hour >= 17
    ]
    assert (
        mon_evening and mon_evening[0][0].hour == 17 and mon_evening[0][0].minute == 30
    )
    fri_afternoon = [
        w for w in windows if w[0].date() == date(2026, 11, 27) and w[0].hour >= 12
    ]
    assert (
        fri_afternoon
        and fri_afternoon[0][0].hour == 12
        and fri_afternoon[0][0].minute == 0
    )


# ---------------------------------------------------------------------------
# 3. Bloqueios 409 (sono protegido e kind="sleep") e validações 422
# ---------------------------------------------------------------------------


def test_rule_sleep_and_validation_guards(api_client):
    client, _ = api_client
    _create_session(client, sleep_start="22:00:00", sleep_end="06:00:00")

    # kind == "sleep" -> 409
    sleep_kind = client.post(
        "/schedule/rules",
        json={
            "label": "Soneca recorrente",
            "kind": "sleep",
            "day_entries": [
                {"weekday": "mon", "start_time": "13:00:00", "end_time": "14:00:00"}
            ],
        },
    )
    assert sleep_kind.status_code == 409

    # Invade sono protegido -> 409
    invade_sleep = client.post(
        "/schedule/rules",
        json={
            "label": "Plantão Noturno",
            "kind": "work",
            "day_entries": [
                {"weekday": "tue", "start_time": "21:00:00", "end_time": "23:00:00"}
            ],
        },
    )
    assert invade_sleep.status_code == 409

    # Entradas idênticas duplicadas -> 422
    dup = client.post(
        "/schedule/rules",
        json={
            "label": "Duplicada",
            "kind": "class",
            "day_entries": [
                {"weekday": "tue", "start_time": "10:00:00", "end_time": "12:00:00"},
                {"weekday": "tue", "start_time": "10:00:00", "end_time": "12:00:00"},
            ],
        },
    )
    assert dup.status_code == 422

    # end_time <= start_time -> 422
    inverted = client.post(
        "/schedule/rules",
        json={
            "label": "Invertida",
            "kind": "class",
            "day_entries": [
                {"weekday": "tue", "start_time": "18:00:00", "end_time": "16:00:00"}
            ],
        },
    )
    assert inverted.status_code == 422

    # until_date < start_date -> 422
    bad_dates = client.post(
        "/schedule/rules",
        json={
            "label": "Datas inválidas",
            "kind": "class",
            "start_date": "2026-11-20",
            "until_date": "2026-11-18",
            "day_entries": [
                {"weekday": "fri", "start_time": "10:00:00", "end_time": "12:00:00"}
            ],
        },
    )
    assert bad_dates.status_code == 422


# ---------------------------------------------------------------------------
# 4. PATCH/DELETE com scope=occurrence vs scope=series e force_fixed
# ---------------------------------------------------------------------------


def test_patch_and_delete_scope_occurrence_vs_series_and_force_fixed(api_client):
    client, db_file = api_client
    _create_session(client)

    created = client.post(
        "/schedule/rules",
        json={
            "label": "Aula de Estatística",
            "kind": "class",
            "fixed": True,
            "start_date": "2026-11-16",
            "until_date": "2026-12-10",
            "day_entries": [
                {
                    "weekday": "tue",
                    "start_time": "16:00:00",
                    "end_time": "18:00:00",
                    "modality": "presencial",
                },
                {
                    "weekday": "thu",
                    "start_time": "16:00:00",
                    "end_time": "18:00:00",
                    "modality": "presencial",
                },
            ],
        },
    ).json()
    rule_id = created["rule_id"]

    tue_week1 = make_recurring_item_id(rule_id, "2026-11-17", 0)
    thu_week1 = make_recurring_item_id(rule_id, "2026-11-19", 1)
    tue_week2 = make_recurring_item_id(rule_id, "2026-11-24", 0)

    # Sem force_fixed=true -> 409 tanto em PATCH quanto em DELETE (occurrence e series)
    assert (
        client.patch(
            f"/schedule/{tue_week1}",
            params={"scope": "occurrence"},
            json={"modality": "remoto"},
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/schedule/{tue_week1}", params={"scope": "occurrence"}
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/schedule/rules/{rule_id}", json={"label": "Novo Nome"}
        ).status_code
        == 409
    )
    assert client.delete(f"/schedule/rules/{rule_id}").status_code == 409

    # PATCH occurrence com horário invadindo sono -> 409 mesmo com force_fixed=true
    bad_override = client.patch(
        f"/schedule/{tue_week1}",
        params={"scope": "occurrence", "force_fixed": "true"},
        json={
            "start": "2026-11-17T21:30:00-03:00",
            "end": "2026-11-17T23:00:00-03:00",
        },
    )
    assert bad_override.status_code == 409

    # PATCH occurrence válido: muda apenas 2026-11-17 para remoto 17h-19h
    patched_occ = client.patch(
        f"/schedule/{tue_week1}",
        params={"scope": "occurrence", "force_fixed": "true"},
        json={
            "start": "2026-11-17T17:00:00-03:00",
            "end": "2026-11-17T19:00:00-03:00",
            "modality": "remoto",
            "label": "Aula de Estatística (Online excepcional)",
        },
    )
    assert patched_occ.status_code == 200, patched_occ.text
    assert patched_occ.json()["modality"] == "remoto"
    assert patched_occ.json()["is_recurring"] is True

    # DELETE occurrence: cancela apenas Quinta 2026-11-19 (skip)
    del_occ = client.delete(
        f"/schedule/{thu_week1}",
        params={"scope": "occurrence", "force_fixed": "true"},
    )
    assert del_occ.status_code == 204
    # Tentar deletar a mesma ocorrência já pulada -> 404
    assert (
        client.delete(
            f"/schedule/{thu_week1}",
            params={"scope": "occurrence", "force_fixed": "true"},
        ).status_code
        == 404
    )

    # Verifica na listagem das 2 semanas: 17/11 sobrescrita, 19/11 pulada, 24/11 e 26/11 intactas
    sched = client.get(
        "/schedule",
        params={
            "horizon_start": "2026-11-16T00:00:00-03:00",
            "horizon_end": "2026-11-30T00:00:00-03:00",
        },
    ).json()
    by_id = {it["item_id"]: it for it in sched["items"]}
    assert thu_week1 not in by_id
    assert by_id[tue_week1]["modality"] == "remoto"
    assert datetime.fromisoformat(by_id[tue_week1]["start"]).hour == 17
    assert by_id[tue_week2]["modality"] == "presencial"
    assert datetime.fromisoformat(by_id[tue_week2]["start"]).hour == 16

    # PATCH scope=series via /schedule/{rec_id}: renomeia toda a série
    patched_series = client.patch(
        f"/schedule/{tue_week2}",
        params={"scope": "series", "force_fixed": "true"},
        json={"label": "Estatística Aplicada"},
    )
    assert patched_series.status_code == 200, patched_series.text
    assert patched_series.json()["label"] == "Estatística Aplicada"

    # PATCH direto em /schedule/rules/{rule_id} com clear_until_date=true
    cleared = client.patch(
        f"/schedule/rules/{rule_id}",
        params={"force_fixed": "true"},
        json={"clear_until_date": True},
    )
    assert cleared.status_code == 200
    assert cleared.json()["until_date"] is None

    # DELETE scope=series via /schedule/{rec_id} apaga a regra e CASCADE apaga exceções
    del_series = client.delete(
        f"/schedule/{tue_week2}",
        params={"scope": "series", "force_fixed": "true"},
    )
    assert del_series.status_code == 204
    assert client.get("/schedule/rules").json()["rules"] == []

    conn = sqlite3.connect(db_file)
    try:
        exc_count = conn.execute(
            "SELECT COUNT(*) FROM schedule_rule_exceptions"
        ).fetchone()[0]
    finally:
        conn.close()
    assert exc_count == 0


# ---------------------------------------------------------------------------
# 5. POST /schedule/optimize respeitando aula recorrente na semana seguinte
# ---------------------------------------------------------------------------


def test_optimize_schedule_respects_recurring_class_next_week(api_client):
    client, _ = api_client
    _create_session(
        client, buffer_minutes=15, sleep_start="22:00:00", sleep_end="06:00:00"
    )

    # Aula recorrente Ter/Qui 16h–18h presencial (com deslocamento 15 min)
    rule_resp = client.post(
        "/schedule/rules",
        json={
            "label": "Aula de Cálculo",
            "kind": "class",
            "fixed": True,
            "start_date": "2026-11-16",
            "day_entries": [
                {
                    "weekday": "tue",
                    "start_time": "16:00:00",
                    "end_time": "18:00:00",
                    "modality": "presencial",
                    "buffer_before_minutes": 15,
                    "buffer_after_minutes": 15,
                },
                {
                    "weekday": "thu",
                    "start_time": "16:00:00",
                    "end_time": "18:00:00",
                    "modality": "presencial",
                    "buffer_before_minutes": 15,
                    "buffer_after_minutes": 15,
                },
            ],
        },
    )
    assert rule_resp.status_code == 201

    # Otimiza na SEMANA SEGUINTE (Terça 2026-11-24 14h–21h): aula ocupa 15:45–18:15!
    opt = client.post(
        "/schedule/optimize",
        json={
            "horizon": {
                "start": "2026-11-24T14:00:00-03:00",
                "end": "2026-11-24T21:00:00-03:00",
            },
            "study_goals": [
                {
                    "goal_id": "calc-rev",
                    "title": "Lista de Cálculo",
                    "duration_minutes": 180,
                    "deadline": "2026-11-24T21:00:00-03:00",
                    "priority": 5,
                }
            ],
        },
    )
    assert opt.status_code == 200, opt.text
    blocks = opt.json()["planning"]["proposed_blocks"]
    assert len(blocks) >= 2

    # Janela bloqueada pela aula recorrente + buffer (15:45–18:15)
    class_blocked = Interval(
        start=datetime(2026, 11, 24, 15, 45, tzinfo=BRT),
        end=datetime(2026, 11, 24, 18, 15, tzinfo=BRT),
    )
    for blk in blocks:
        blk_iv = Interval(
            start=datetime.fromisoformat(blk["start"]),
            end=datetime.fromisoformat(blk["end"]),
        )
        assert not overlaps(blk_iv, class_blocked), (
            f"Bloco {blk} invadiu aula recorrente na semana seguinte!"
        )


# ---------------------------------------------------------------------------
# 6. Exportação .ics e espelho schedule_sync com regras recorrentes
# ---------------------------------------------------------------------------


def test_ics_export_includes_expanded_recurring_rules_and_respects_until_date(
    api_client,
):
    client, _ = api_client
    _create_session(client)

    # Regra semanal às terças até 2026-12-01 (3 terças: 17/11, 24/11, 01/12)
    rule = client.post(
        "/schedule/rules",
        json={
            "label": "Mentoria Semanal",
            "kind": "class",
            "fixed": True,
            "start_date": "2026-11-16",
            "until_date": "2026-12-01",
            "day_entries": [
                {
                    "weekday": "tue",
                    "start_time": "16:00:00",
                    "end_time": "17:00:00",
                    "modality": "remoto",
                }
            ],
        },
    ).json()
    rule_id = rule["rule_id"]

    # Pula a segunda terça (2026-11-24)
    skip_id = make_recurring_item_id(rule_id, "2026-11-24", 0)
    assert (
        client.delete(
            f"/schedule/{skip_id}",
            params={"scope": "occurrence", "force_fixed": "true"},
        ).status_code
        == 204
    )

    ics_resp = client.get("/schedule/export.ics")
    assert ics_resp.status_code == 200
    raw = ics_resp.text
    assert f"UID:rec:{rule_id}:2026-11-17:0@vezo" in raw
    assert f"UID:rec:{rule_id}:2026-11-24:0@vezo" not in raw
    assert f"UID:rec:{rule_id}:2026-12-01:0@vezo" in raw
    assert raw.count("BEGIN:VEVENT") == 2

    # Também valida build_calendar direto passando `rules`
    direct_rule = ScheduleRuleResponse.model_validate(rule)
    direct_ics = build_calendar(
        [],
        timezone_name="America/Sao_Paulo",
        now=NOW_MONDAY,
        rules=[direct_rule],
    )
    assert direct_ics.count("BEGIN:VEVENT") == 3


def test_schedule_sync_serializes_and_indexes_recurring_rules():
    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start=time(22, 0),
        sleep_end=time(6, 0),
    )
    rule = ScheduleRuleResponse(
        rule_id="rul-res-01",
        label="Residência IA",
        kind="work",
        fixed=True,
        allow_overlap=False,
        start_date=date(2026, 11, 16),
        until_date=None,
        day_entries=[
            RecurrenceDayEntry(
                weekday="mon",
                start_time=time(8, 0),
                end_time=time(17, 0),
                modality="presencial",
                buffer_before_minutes=30,
                buffer_after_minutes=30,
            ),
            RecurrenceDayEntry(
                weekday="fri",
                start_time=time(8, 0),
                end_time=time(12, 0),
                modality="remoto",
                buffer_before_minutes=0,
                buffer_after_minutes=0,
            ),
        ],
        created_at="2026-11-16T07:00:00+00:00",
        updated_at="2026-11-16T07:00:00+00:00",
    )

    md = build_schedule_mirror_markdown(
        items=[],
        goals=[],
        preferences=prefs,
        now=NOW_MONDAY,
        rules=[rule],
    )
    assert "## Rotina Semanal Recorrente" in md
    assert "Residência IA" in md
    assert "Seg 08:00–17:00 (Presencial, ida 30 min / volta 30 min)" in md
    assert "Sex 08:00–12:00 (Remoto)" in md
    assert "Nenhum compromisso cadastrado" not in md

    # Syncer indexa quando há apenas regras recorrentes (sem items avulsos)
    db = QdrantClient(":memory:")
    real_close = db.close
    db.close = lambda: None  # type: ignore[method-assign]
    embedder = _FakeEmbedder()
    syncer = ScheduleMirrorSyncer(
        client_factory=lambda **_kw: db,
        embedder_factory=lambda: embedder,
    )
    try:
        assert (
            syncer.sync(
                session_id="sess-rec",
                items=[],
                goals=[],
                rules=[rule],
                preferences=prefs,
                now=NOW_MONDAY,
            )
            is True
        )
        points, _ = db.scroll(PRIVATE_COLLECTION, with_payload=True)
        assert len(points) >= 1
        assert all(p.payload["source"] == SCHEDULE_MIRROR_SOURCE for p in points)

        # Segunda chamada igual -> cache hit (False)
        assert (
            syncer.sync(
                session_id="sess-rec",
                items=[],
                goals=[],
                rules=[rule],
                preferences=prefs,
                now=NOW_MONDAY,
            )
            is False
        )
    finally:
        real_close()


def test_recurring_travel_buffer_must_respect_sleep(api_client):
    client, _ = api_client
    _create_session(client, sleep_start="23:00:00", sleep_end="06:00:00")
    rule = {
        "label": "Aula",
        "kind": "class",
        "day_entries": [
            {
                "weekday": "tue",
                "start_time": "22:00:00",
                "end_time": "23:00:00",
                "buffer_after_minutes": 10,
            }
        ],
    }
    conflict = client.post("/schedule/rules", json=rule)
    assert conflict.status_code == 409
    assert "deslocamento" in conflict.json()["detail"]
    rule["day_entries"][0]["end_time"] = "22:50:00"
    assert client.post("/schedule/rules", json=rule).status_code == 201
