"""Sincronização atômica de snapshot SQLite com Azure Blob Storage via HTTPS SAS URL.

Projetado para ambientes Azure Container Apps Express (que não suportam montagem de
volumes SMB/Azure Files) com `Active Revisions Mode = Single`, `maxReplicas = 1` e
1 worker `uvicorn`:
- Restaura `vezo.db` no startup a partir do Blob privado (ou inicia vazio em HTTP 404).
- Envia snapshot consistente (`sqlite3.Connection.backup`) após cada commit com escrita.
- Zero dependências externas (usa apenas `urllib.request` e `sqlite3` da stdlib).
- Nunca expõe a SAS URL ou query string em logs, exceções ou `/health`.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"
BLOB_SYNC_ENV_VAR = "VEZO_DB_BLOB_SAS_URL"
_USER_AGENT = "vezo-blob-sync/1.0"


def _sanitize_error(exc: Exception) -> str:
    """Retorna descrição curta sem jamais incluir URL, host completo ou token SAS."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    return type(exc).__name__


class AzureBlobSqliteSync:
    """Sincroniza um arquivo SQLite local com um Block Blob privado no Azure."""

    def __init__(
        self,
        sas_url: str,
        *,
        timeout_seconds: float = 15.0,
        urlopen_fn: Callable[..., Any] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        allow_insecure: bool = False,
    ) -> None:
        cleaned = sas_url.strip()
        parsed = urlparse(cleaned)
        if not cleaned or not parsed.netloc:
            raise ValueError("VEZO_DB_BLOB_SAS_URL inválida.")
        if parsed.scheme != "https" and not (
            allow_insecure and parsed.scheme == "http"
        ):
            raise ValueError("VEZO_DB_BLOB_SAS_URL deve usar HTTPS.")
        self._sas_url = cleaned
        self._timeout = timeout_seconds
        self._urlopen = urlopen_fn or urllib.request.urlopen
        self._sleep = sleep_fn
        self._healthy = False
        self._last_error: str | None = None

    @classmethod
    def from_env(cls) -> AzureBlobSqliteSync | None:
        raw = os.getenv(BLOB_SYNC_ENV_VAR, "").strip()
        if not raw:
            return None
        return cls(raw)

    @property
    def is_healthy(self) -> bool:
        return self._healthy

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def restore_if_exists(self, db_path: Path) -> bool:
        """Baixa o snapshot remoto para `db_path` (atômico). Retorna True se restaurou."""
        req = urllib.request.Request(
            self._sas_url,
            headers={"User-Agent": _USER_AGENT},
            method="GET",
        )
        try:
            with self._urlopen(req, timeout=self._timeout) as resp:
                status = getattr(resp, "status", 200)
                if status == 404:
                    self._healthy = True
                    self._last_error = None
                    return False
                data = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self._healthy = True
                self._last_error = None
                return False
            self._healthy = False
            self._last_error = _sanitize_error(exc)
            logger.warning(
                "Falha ao restaurar SQLite do Azure Blob (%s).", self._last_error
            )
            return False
        except Exception as exc:
            self._healthy = False
            self._last_error = _sanitize_error(exc)
            logger.warning(
                "Falha de rede ao restaurar SQLite do Azure Blob (%s).",
                self._last_error,
            )
            return False

        if len(data) < 100 or not data.startswith(SQLITE_MAGIC_HEADER):
            self._healthy = False
            self._last_error = "InvalidSqlitePayload"
            logger.warning(
                "Blob remoto rejeitado: payload não possui cabeçalho SQLite válido."
            )
            return False

        db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = db_path.parent / f".{db_path.name}.restore.tmp"
        try:
            with tmp_path.open("wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, db_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        self._healthy = True
        self._last_error = None
        return True

    def push_connection_snapshot(self, conn: sqlite3.Connection, db_path: Path) -> bool:
        """Gera snapshot consistente via `conn.backup` e envia ao Azure Blob."""
        db_path.parent.mkdir(parents=True, exist_ok=True)
        snap_path = db_path.parent / f".{db_path.name}.snap.tmp"
        try:
            snap_conn = sqlite3.connect(snap_path)
            try:
                conn.backup(snap_conn)
            finally:
                snap_conn.close()
            payload = snap_path.read_bytes()
        except Exception as exc:
            self._healthy = False
            self._last_error = _sanitize_error(exc)
            logger.warning(
                "Falha ao gerar snapshot SQLite local (%s).", self._last_error
            )
            return False
        finally:
            if snap_path.exists():
                try:
                    snap_path.unlink()
                except OSError:
                    pass

        if len(payload) < 100 or not payload.startswith(SQLITE_MAGIC_HEADER):
            self._healthy = False
            self._last_error = "InvalidLocalSnapshot"
            return False

        return self._put_bytes(payload)

    def push_file_snapshot(self, db_path: Path) -> bool:
        """Abre conexão segura com `db_path` e envia snapshot atual ao Azure Blob."""
        if not db_path.is_file():
            return False
        conn = sqlite3.connect(db_path, timeout=15.0)
        try:
            return self.push_connection_snapshot(conn, db_path)
        finally:
            conn.close()

    def _put_bytes(self, payload: bytes) -> bool:
        headers = {
            "x-ms-blob-type": "BlockBlob",
            "Content-Type": "application/x-sqlite3",
            "Content-Length": str(len(payload)),
            "User-Agent": _USER_AGENT,
        }
        last_err: Exception | None = None
        for attempt in range(2):
            req = urllib.request.Request(
                self._sas_url,
                data=payload,
                headers=headers,
                method="PUT",
            )
            try:
                with self._urlopen(req, timeout=self._timeout) as resp:
                    status = getattr(resp, "status", 201)
                    if 200 <= status < 300:
                        self._healthy = True
                        self._last_error = None
                        return True
                    last_err = RuntimeError(f"HTTP {status}")
            except Exception as exc:
                last_err = exc
            if attempt == 0:
                self._sleep(0.2)

        self._healthy = False
        self._last_error = _sanitize_error(last_err) if last_err else "UnknownError"
        logger.warning(
            "Falha ao sincronizar snapshot SQLite no Azure Blob (%s).",
            self._last_error,
        )
        return False
