"""Testes da Fase 6A — Acesso Multiplataforma (QR Code + Código curto 5 min, zero PII)."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.dependencies import SESSION_COOKIE_NAME
from src.api.main import create_app
from src.api.storage import (
    PAIRING_ALPHABET,
    VezoStore,
    hash_pairing_code,
    hash_session_token,
    normalize_pairing_code,
)

BRT = timezone(timedelta(hours=-3))


class MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.current = initial

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        self.current = self.current + timedelta(seconds=seconds)


def _create_session(client: TestClient, **body) -> dict:
    payload = {"consent_accepted": True, **body}
    resp = client.post("/sessions", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_pairing_code_format_normalization_shared_routine_and_single_use(
    tmp_path: Path,
):
    """Gera código XXXX-XXXX-XXXX, pareia 2º dispositivo sem hífens/lowercase e impede reuso."""
    db_file = tmp_path / "pair.db"
    clock = MutableClock(datetime(2026, 12, 3, 12, 0, tzinfo=BRT))
    app = create_app(db_path=db_file, now_provider=clock)

    with TestClient(app) as dev1, TestClient(app) as dev2, TestClient(app) as dev3:
        sess1 = _create_session(dev1, timezone="America/Sao_Paulo", buffer_minutes=15)

        # Dispositivo 1 cadastra compromisso fixo e altera preferência
        item_resp = dev1.post(
            "/schedule",
            json={
                "start": "2026-12-03T14:00:00-03:00",
                "end": "2026-12-03T16:00:00-03:00",
                "label": "Aula de Redes",
                "kind": "class",
                "fixed": True,
            },
        )
        assert item_resp.status_code == 201

        # Gera código de pareamento
        code_resp = dev1.post("/sessions/pairing-code")
        assert code_resp.status_code == 201, code_resp.text
        data = code_resp.json()
        code = data["code"]
        assert re.fullmatch(
            rf"[{PAIRING_ALPHABET}]{{4}}-[{PAIRING_ALPHABET}]{{4}}-[{PAIRING_ALPHABET}]{{4}}",
            code,
        )
        assert data["expires_in_seconds"] == 300
        assert data["pair_path"] == f"/conectar#code={code}"
        assert "no-store" in code_resp.headers.get("cache-control", "").lower()

        # Código em claro NUNCA deve estar salvo no SQLite (apenas SHA-256)
        conn = sqlite3.connect(db_file)
        try:
            stored_hashes = [
                row[0] for row in conn.execute("SELECT code_hash FROM pairing_codes")
            ]
        finally:
            conn.close()
        assert code not in stored_hashes
        assert normalize_pairing_code(code) not in stored_hashes
        assert hash_pairing_code(normalize_pairing_code(code)) in stored_hashes

        # Dispositivo 2 pareia enviando código em minúsculas, sem hífens e com espaços
        messy_code = f"  {code.lower().replace('-', '  ')}  "
        link_resp = dev2.post(
            "/sessions/link",
            json={"code": messy_code, "device_label": "Notebook pessoal"},
        )
        assert link_resp.status_code == 200, link_resp.text
        link_data = link_resp.json()
        assert link_data["session_id"] == sess1["session_id"]
        assert link_data["session_token"] is None  # Cookie HttpOnly apenas

        set_cookie = link_resp.headers.get("set-cookie", "").lower()
        assert f"{SESSION_COOKIE_NAME}=" in set_cookie
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie
        assert "max-age=2592000" in set_cookie

        # Dispositivo 2 vê exatamente a mesma agenda e preferências
        sched2 = dev2.get("/schedule")
        assert sched2.status_code == 200
        assert sched2.json()["preferences"]["buffer_minutes"] == 15
        assert [i["label"] for i in sched2.json()["items"]] == ["Aula de Redes"]

        # Alteração feita pelo dispositivo 2 reflete imediatamente no dispositivo 1
        add2 = dev2.post(
            "/schedule",
            json={
                "start": "2026-12-03T17:00:00-03:00",
                "end": "2026-12-03T18:00:00-03:00",
                "label": "Revisão no Notebook",
                "kind": "study",
                "fixed": False,
            },
        )
        assert add2.status_code == 201
        assert len(dev1.get("/schedule").json()["items"]) == 2

        # Reuso do mesmo código em um 3º dispositivo -> 401 genérico
        reuse = dev3.post("/sessions/link", json={"code": code})
        assert reuse.status_code == 401
        assert reuse.json()["detail"] == "Código inválido ou expirado."


def test_pairing_code_expiration_and_previous_code_invalidation(tmp_path: Path):
    """Código expirado após 5 min retorna 401 genérico; novo código invalida o anterior."""
    clock = MutableClock(datetime(2026, 12, 3, 12, 0, tzinfo=BRT))
    app = create_app(db_path=tmp_path / "exp.db", now_provider=clock)

    with TestClient(app) as dev1, TestClient(app) as dev2:
        _create_session(dev1)

        code_a = dev1.post("/sessions/pairing-code").json()["code"]
        code_b = dev1.post("/sessions/pairing-code").json()["code"]
        assert code_a != code_b

        # Código anterior foi invalidado imediatamente ao gerar novo código
        old_attempt = dev2.post("/sessions/link", json={"code": code_a})
        assert old_attempt.status_code == 401
        assert old_attempt.json()["detail"] == "Código inválido ou expirado."

        # Avança 301s -> código B expira -> mesma mensagem genérica 401
        clock.advance(301)
        expired_attempt = dev2.post("/sessions/link", json={"code": code_b})
        assert expired_attempt.status_code == 401
        assert expired_attempt.json()["detail"] == "Código inválido ou expirado."


def test_rate_limits_on_link_and_pairing_code_with_retry_after(tmp_path: Path):
    """Rate limit: 10 tentativas/5min por IP via X-Forwarded-For, global 60/5min e 5 códigos/5min."""
    clock = MutableClock(datetime(2026, 12, 3, 12, 0, tzinfo=BRT))
    app = create_app(db_path=tmp_path / "rl.db", now_provider=clock)

    with TestClient(app) as dev1, TestClient(app) as attacker:
        _create_session(dev1)

        # 1. POST /sessions/pairing-code: 5 códigos permitidos, 6º -> 429 + Retry-After
        for _ in range(5):
            r = dev1.post("/sessions/pairing-code")
            assert r.status_code == 201
        blocked_gen = dev1.post("/sessions/pairing-code")
        assert blocked_gen.status_code == 429
        assert int(blocked_gen.headers["Retry-After"]) >= 1

        # 2. POST /sessions/link: 10 tentativas por IP (via X-Forwarded-For), 11ª -> 429 + Retry-After
        xff_ip1 = {"X-Forwarded-For": "203.0.113.10, 10.0.0.1"}
        for _ in range(10):
            r = attacker.post(
                "/sessions/link",
                json={"code": "AAAA-BBBB-CCCC"},
                headers=xff_ip1,
            )
            assert r.status_code == 401
        blocked_ip1 = attacker.post(
            "/sessions/link",
            json={"code": "AAAA-BBBB-CCCC"},
            headers=xff_ip1,
        )
        assert blocked_ip1.status_code == 429
        assert int(blocked_ip1.headers["Retry-After"]) >= 1

        # Outro IP distinto ainda passa dentro do limite global (60/5min)
        xff_ip2 = {"X-Forwarded-For": "198.51.100.22"}
        other_ip = attacker.post(
            "/sessions/link",
            json={"code": "AAAA-BBBB-CCCC"},
            headers=xff_ip2,
        )
        assert other_ip.status_code == 401

        # Circuit breaker global (60 tentativas no total): já temos 10 + 1 = 11; mais 49 de IPs diferentes
        for idx in range(49):
            ip_hdr = {"X-Forwarded-For": f"198.51.100.{30 + (idx // 5)}"}
            res = attacker.post(
                "/sessions/link",
                json={"code": "AAAA-BBBB-CCCC"},
                headers=ip_hdr,
            )
            assert res.status_code == 401

        # 61ª tentativa global -> 429 mesmo de um IP inédito!
        global_blocked = attacker.post(
            "/sessions/link",
            json={"code": "AAAA-BBBB-CCCC"},
            headers={"X-Forwarded-For": "192.0.2.99"},
        )
        assert global_blocked.status_code == 429
        assert int(global_blocked.headers["Retry-After"]) >= 1


def test_devices_list_revoke_others_and_no_resurrection_on_restart(tmp_path: Path):
    """GET /sessions/devices e DELETE /sessions/devices/others desconectam só os outros aparelhos."""
    db_file = tmp_path / "devices.db"
    clock = MutableClock(datetime(2026, 12, 3, 12, 0, tzinfo=BRT))
    app1 = create_app(db_path=db_file, now_provider=clock)

    with TestClient(app1) as dev1, TestClient(app1) as dev2:
        sess1 = _create_session(dev1)
        raw_token_1 = sess1["session_token"]
        hash_1 = hash_session_token(raw_token_1)

        code = dev1.post("/sessions/pairing-code").json()["code"]
        assert (
            dev2.post(
                "/sessions/link",
                json={"code": code, "device_label": "Celular Android"},
            ).status_code
            == 200
        )

        # Lista dispositivos pelo dev2: 2 dispositivos, apenas dev2 marcado is_current=True
        listed = dev2.get("/sessions/devices")
        assert listed.status_code == 200
        body = listed.json()
        assert body["total"] == 2
        assert len(body["devices"]) == 2
        current_flags = [d["is_current"] for d in body["devices"]]
        assert current_flags.count(True) == 1
        assert current_flags.count(False) == 1

        # Nunca expõe token bruto nem hash SHA-256 completo (device_id tem 12 chars)
        for dev_info in body["devices"]:
            assert len(dev_info["device_id"]) == 12
            assert dev_info["device_id"] != raw_token_1
            assert dev_info["device_id"] != hash_1

        # dev2 desconecta todos os outros dispositivos (revoga dev1)
        revoked = dev2.delete("/sessions/devices/others")
        assert revoked.status_code == 200
        assert revoked.json() == {"revoked_count": 1, "remaining_devices": 1}

        # dev1 perde acesso (401), dev2 continua autenticado
        assert dev1.get("/schedule").status_code == 401
        assert dev2.get("/schedule").status_code == 200
        assert dev2.get("/sessions/devices").json()["total"] == 1

    # Reinício da aplicação sobre o mesmo banco NÃO pode ressuscitar o token revogado de dev1
    app2 = create_app(db_path=db_file, now_provider=clock)
    with TestClient(app2) as restarted:
        assert (
            restarted.get(
                "/schedule", headers={"X-Session-Token": raw_token_1}
            ).status_code
            == 401
        )


def test_logout_single_device_keeps_other_device_and_data_alive(tmp_path: Path):
    """POST /sessions/logout desconecta apenas o aparelho atual, mantendo o outro vivo."""
    db_file = tmp_path / "logout.db"
    clock = MutableClock(datetime(2026, 12, 3, 12, 0, tzinfo=BRT))
    app1 = create_app(db_path=db_file, now_provider=clock)

    with TestClient(app1) as dev1, TestClient(app1) as dev2:
        sess1 = _create_session(dev1)
        raw_token_1 = sess1["session_token"]
        dev1.post(
            "/schedule",
            json={
                "start": "2026-12-03T14:00:00-03:00",
                "end": "2026-12-03T15:00:00-03:00",
                "label": "Monitoria",
                "kind": "class",
                "fixed": True,
            },
        )

        code = dev1.post("/sessions/pairing-code").json()["code"]
        assert dev2.post("/sessions/link", json={"code": code}).status_code == 200

        # dev1 faz logout -> desconecta só dev1
        logout = dev1.post("/sessions/logout")
        assert logout.status_code == 200
        assert logout.json()["status"] == "logged_out"

        # dev1 não autentica mais nem com cookie nem com X-Session-Token antigo
        assert dev1.get("/schedule").status_code == 401
        assert (
            dev1.get("/schedule", headers={"X-Session-Token": raw_token_1}).status_code
            == 401
        )

        # dev2 continua vivo com a rotina intacta
        sched2 = dev2.get("/schedule")
        assert sched2.status_code == 200
        assert [i["label"] for i in sched2.json()["items"]] == ["Monitoria"]
        assert dev2.get("/sessions/devices").json()["total"] == 1

    # Após reinício, token de dev1 segue revogado (sem ressurreição pelo backfill)
    app2 = create_app(db_path=db_file, now_provider=clock)
    with TestClient(app2) as restarted:
        assert (
            restarted.get(
                "/schedule", headers={"X-Session-Token": raw_token_1}
            ).status_code
            == 401
        )


def test_delete_session_me_disconnects_all_devices_via_cascade(
    tmp_path: Path, monkeypatch
):
    """DELETE /sessions/me derruba ambos os dispositivos e remove tokens/códigos em cascata."""
    import src.data_pipeline.retrieval as retrieval_mod

    def _no_local_qdrant(*_args, **_kwargs):
        raise FileNotFoundError("no local qdrant")

    monkeypatch.setattr(retrieval_mod, "get_client", _no_local_qdrant)

    db_file = tmp_path / "cascade.db"
    app = create_app(db_path=db_file)

    with TestClient(app) as dev1, TestClient(app) as dev2:
        _create_session(dev1)
        code = dev1.post("/sessions/pairing-code").json()["code"]
        assert dev2.post("/sessions/link", json={"code": code}).status_code == 200

        # Gera mais um código pendente antes de apagar a sessão
        assert dev1.post("/sessions/pairing-code").status_code == 201

        # Apaga sessão pelo dev1
        rev = dev1.delete("/sessions/me")
        assert rev.status_code == 200
        assert rev.json()["status"] == "revoked"
        assert rev.json()["session_deleted"] is True

        # Ambos os dispositivos recebem 401 imediatamente
        assert dev1.get("/schedule").status_code == 401
        assert dev2.get("/schedule").status_code == 401

    # Confirma ON DELETE CASCADE no SQLite
    conn = sqlite3.connect(db_file)
    try:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM session_tokens").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM pairing_codes").fetchone()[0] == 0
    finally:
        conn.close()


def test_idempotent_backfill_from_legacy_database_without_session_tokens(
    tmp_path: Path,
):
    """Banco legado sem session_tokens faz backfill idempotente e preserva sessões existentes."""
    db_file = tmp_path / "legacy_multiplatform.db"
    legacy_raw_token = "legacy-opaque-token-123456"
    legacy_hash = hash_session_token(legacy_raw_token)
    now_iso = datetime(2026, 11, 1, 10, 0, tzinfo=UTC).isoformat()

    conn = sqlite3.connect(db_file)
    try:
        conn.executescript(
            """
            CREATE TABLE sessions (
                session_id TEXT PRIMARY KEY,
                token_hash TEXT UNIQUE NOT NULL,
                schedule_version INTEGER NOT NULL DEFAULT 1,
                timezone TEXT NOT NULL DEFAULT 'America/Sao_Paulo',
                sleep_start TEXT NOT NULL DEFAULT '22:00:00',
                sleep_end TEXT NOT NULL DEFAULT '06:00:00',
                buffer_minutes INTEGER NOT NULL DEFAULT 10,
                max_block_minutes INTEGER NOT NULL DEFAULT 60,
                min_block_minutes INTEGER NOT NULL DEFAULT 30,
                consent_accepted INTEGER NOT NULL DEFAULT 0,
                consent_timestamp TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            INSERT INTO sessions (
                session_id, token_hash, schedule_version, timezone,
                sleep_start, sleep_end, buffer_minutes, max_block_minutes,
                min_block_minutes, consent_accepted, consent_timestamp,
                created_at, updated_at
            ) VALUES (?, ?, 3, 'America/Sao_Paulo', '22:00:00', '06:00:00',
                      10, 60, 30, 1, ?, ?, ?)
            """,
            ("sess-legacy-01", legacy_hash, now_iso, now_iso, now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    # 1ª inicialização executa backfill
    app1 = create_app(db_path=db_file)
    with TestClient(app1) as client:
        me = client.get("/sessions/me", headers={"X-Session-Token": legacy_raw_token})
        assert me.status_code == 200
        assert me.json()["session_id"] == "sess-legacy-01"
        assert me.json()["schedule_version"] == 3

        devs = client.get(
            "/sessions/devices", headers={"X-Session-Token": legacy_raw_token}
        )
        assert devs.status_code == 200
        assert devs.json()["total"] == 1
        assert devs.json()["devices"][0]["device_label"] == "Dispositivo principal"
        assert devs.json()["devices"][0]["is_current"] is True

    # 2ª inicialização (reabertura do banco) continua idempotente (1 linha em session_tokens)
    store2 = VezoStore(db_file)
    assert store2.ping() is True
    assert len(store2.list_session_devices("sess-legacy-01")) == 1


def test_touch_session_token_if_stale_avoids_frequent_writes(tmp_path: Path):
    """touch_session_token_if_stale só grava no SQLite após min_interval_seconds (300s)."""
    store = VezoStore(tmp_path / "touch.db")
    t0 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    _sess, raw_token = store.create_session(now=t0)
    token_hash = hash_session_token(raw_token)

    # Dentro de 300s -> não atualiza (False)
    assert (
        store.touch_session_token_if_stale(
            token_hash, min_interval_seconds=300, now=t0 + timedelta(seconds=60)
        )
        is False
    )
    # Após 300s -> atualiza (True)
    assert (
        store.touch_session_token_if_stale(
            token_hash, min_interval_seconds=300, now=t0 + timedelta(seconds=301)
        )
        is True
    )
    # Nova chamada logo em seguida -> não atualiza (False)
    assert (
        store.touch_session_token_if_stale(
            token_hash, min_interval_seconds=300, now=t0 + timedelta(seconds=350)
        )
        is False
    )
