"""Testes unitários e de integração da persistência SQLite via Azure Blob SAS."""

from __future__ import annotations

import logging
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.agents.analysis_planning_agent import AnalysisPlanningAgent
from src.agents.demo import SimulatedLLM, SimulatedRetriever
from src.agents.orchestrator import MultiAgentOrchestrator
from src.agents.research_agent import ResearchAgent
from src.agents.validation_agent import ValidationAgent
from src.api.blob_sync import SQLITE_MAGIC_HEADER, AzureBlobSqliteSync
from src.api.main import create_app

BRT = timezone(timedelta(hours=-3))


def _make_simulated_orchestrator() -> MultiAgentOrchestrator:
    llm = SimulatedLLM()
    return MultiAgentOrchestrator(
        ResearchAgent(SimulatedRetriever(), llm),
        AnalysisPlanningAgent(llm),
        ValidationAgent(llm),
        llm,
        mode="simulated",
    )


class _FakeBlobResponse:
    def __init__(self, status: int, body: bytes = b"") -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeBlobResponse:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None


class _InMemoryAzureBlob:
    """Simula um Block Blob privado no Azure em memória (zero rede)."""

    def __init__(self) -> None:
        self.data: bytes | None = None
        self.get_calls = 0
        self.put_calls = 0
        self.fail_next_puts = 0

    def urlopen(self, req: Any, timeout: float = 15.0) -> _FakeBlobResponse:
        method = req.get_method()
        if method == "GET":
            self.get_calls += 1
            if self.data is None:
                raise urllib.error.HTTPError(
                    req.full_url, 404, "BlobNotFound", hdrs=None, fp=None
                )
            return _FakeBlobResponse(200, self.data)
        if method == "PUT":
            self.put_calls += 1
            headers = {k.lower(): v for k, v in req.header_items()}
            assert headers.get("x-ms-blob-type") == "BlockBlob"
            if self.fail_next_puts > 0:
                self.fail_next_puts -= 1
                raise urllib.error.HTTPError(
                    req.full_url, 503, "ServerBusy", hdrs=None, fp=None
                )
            self.data = bytes(req.data)
            return _FakeBlobResponse(201)
        raise AssertionError(f"Método inesperado: {method}")


def test_blob_sync_survives_scale_to_zero_and_skips_puts_on_reads(
    tmp_path: Path,
) -> None:
    remote_blob = _InMemoryAzureBlob()
    sas_url = "https://stvezomvp.blob.core.windows.net/vezo-db/vezo.db?sp=rcw&sig=fake"
    now = datetime(2026, 12, 3, 12, 0, tzinfo=BRT)

    # 1. Primeiro boot (container efêmero 1, Blob retorna 404 inicialmente)
    sync_1 = AzureBlobSqliteSync(
        sas_url, urlopen_fn=remote_blob.urlopen, sleep_fn=lambda _s: None
    )
    app_1 = create_app(
        db_path=tmp_path / "container_1" / "vezo.db",
        orchestrator_provider=_make_simulated_orchestrator,
        now_provider=lambda: now,
        blob_sync=sync_1,
    )

    with TestClient(app_1) as client_1:
        health = client_1.get("/health").json()
        assert health["db_ok"] is True
        assert health["db_persistent"] is True
        assert remote_blob.get_calls == 1
        assert remote_blob.put_calls == 0

        # Cria sessão + regra recorrente flexível
        sess_resp = client_1.post("/sessions", json={"consent_accepted": True})
        assert sess_resp.status_code == 201
        token = sess_resp.json()["session_token"]
        assert remote_blob.put_calls >= 1

        rule_resp = client_1.post(
            "/schedule/rules",
            json={
                "label": "Residência em IA",
                "kind": "work",
                "fixed": True,
                "start_date": "2026-12-03",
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
        assert rule_resp.status_code == 201
        assert remote_blob.data is not None
        assert remote_blob.data.startswith(SQLITE_MAGIC_HEADER)

        # Leituras puras (GET) NÃO devem disparar PUT no Azure Blob
        puts_before_reads = remote_blob.put_calls
        assert client_1.get("/sessions/me").status_code == 200
        assert client_1.get("/schedule").status_code == 200
        assert client_1.get("/schedule/rules").status_code == 200
        assert remote_blob.put_calls == puts_before_reads

    # 2. Simula scale-to-zero / novo container com disco efêmero completamente vazio
    fresh_db_path = tmp_path / "container_2_fresh" / "vezo.db"
    assert not fresh_db_path.exists()

    sync_2 = AzureBlobSqliteSync(
        sas_url, urlopen_fn=remote_blob.urlopen, sleep_fn=lambda _s: None
    )
    app_2 = create_app(
        db_path=fresh_db_path,
        orchestrator_provider=_make_simulated_orchestrator,
        now_provider=lambda: now,
        blob_sync=sync_2,
    )

    with TestClient(app_2) as client_2:
        health_2 = client_2.get("/health").json()
        assert health_2["db_ok"] is True
        assert health_2["db_persistent"] is True

        # Sessão e regra recorrente sobreviveram integralmente!
        me = client_2.get("/sessions/me", headers={"X-Session-Token": token})
        assert me.status_code == 200
        rules = client_2.get("/schedule/rules", headers={"X-Session-Token": token})
        assert rules.status_code == 200
        assert len(rules.json()["rules"]) == 1
        assert rules.json()["rules"][0]["label"] == "Residência em IA"


def test_blob_sync_retries_transient_put_and_never_leaks_sas(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    remote_blob = _InMemoryAzureBlob()
    remote_blob.fail_next_puts = 1
    secret_sig = "SUPER_SECRET_SAS_TOKEN_98765"
    sas_url = f"https://stvezomvp.blob.core.windows.net/vezo-db/vezo.db?sp=rcw&sig={secret_sig}"

    sleeps: list[float] = []
    sync = AzureBlobSqliteSync(
        sas_url, urlopen_fn=remote_blob.urlopen, sleep_fn=sleeps.append
    )
    app = create_app(
        db_path=tmp_path / "retry.db",
        orchestrator_provider=_make_simulated_orchestrator,
        blob_sync=sync,
    )
    with TestClient(app) as client:
        resp = client.post("/sessions", json={"consent_accepted": True})
        assert resp.status_code == 201
        assert sync.is_healthy is True
        assert sleeps == [0.2]
        assert remote_blob.put_calls == 2

    # Simula erro permanente 403 -> erro sanitizado, zero vazamento do token SAS
    def forbidden_urlopen(req: Any, timeout: float = 15.0) -> Any:
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", hdrs=None, fp=None)

    with caplog.at_level(logging.WARNING):
        bad_sync = AzureBlobSqliteSync(
            sas_url, urlopen_fn=forbidden_urlopen, sleep_fn=lambda _s: None
        )
        assert bad_sync.restore_if_exists(tmp_path / "fail.db") is False
        assert bad_sync.is_healthy is False
        assert bad_sync.last_error == "HTTP 403"
        assert secret_sig not in (bad_sync.last_error or "")
        assert secret_sig not in caplog.text


def test_blob_sync_rejects_corrupt_payload_and_insecure_http(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        AzureBlobSqliteSync("http://example.com/vezo.db?sig=abc")

    corrupt_blob = _InMemoryAzureBlob()
    corrupt_blob.data = b"not a valid sqlite file"
    sync = AzureBlobSqliteSync(
        "https://stvezomvp.blob.core.windows.net/vezo-db/vezo.db?sig=abc",
        urlopen_fn=corrupt_blob.urlopen,
    )
    target = tmp_path / "corrupt.db"
    assert sync.restore_if_exists(target) is False
    assert sync.is_healthy is False
    assert sync.last_error == "InvalidSqlitePayload"
    assert not target.exists()
