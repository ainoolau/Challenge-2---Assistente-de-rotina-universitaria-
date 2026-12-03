"""Persistência leve e transacional em SQLite para sessões, agenda, propostas e chat."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal, cast
from uuid import uuid4

from src.core.schemas import ProposedBlock, ScheduleModality, ScheduleSlot, StudyGoal

from .blob_sync import AzureBlobSqliteSync
from .schemas import (
    ChatHistoryMessage,
    CitationItem,
    RecurrenceDayEntry,
    ScheduleImportOperationResponse,
    ScheduleItemCreate,
    ScheduleItemResponse,
    ScheduleRuleCreate,
    ScheduleRuleResponse,
    SessionCreateRequest,
    SessionPreferences,
)

PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIRING_CODE_LENGTH = 12


def _now_iso(now: datetime | None = None) -> str:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return current.isoformat(timespec="microseconds")


def hash_session_token(raw_token: str) -> str:
    """Deriva hash SHA-256 do token opaco de sessão (nunca persiste o token bruto)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def normalize_pairing_code(raw_code: str) -> str:
    """Remove hífens/espaços/símbolos e normaliza código curto de pareamento em maiúsculas."""
    return re.sub(r"[^A-Z0-9]", "", raw_code.upper())


def hash_pairing_code(normalized_code: str) -> str:
    """Deriva hash SHA-256 do código normalizado (nunca persiste o código em claro)."""
    return hashlib.sha256(normalized_code.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    schedule_version: int
    preferences: SessionPreferences
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ProposalRecord:
    proposal_id: str
    session_id: str
    proposal_type: str
    base_version: int
    status: str
    payload: dict[str, Any]
    created_at: str
    resolved_at: str | None


@dataclass(frozen=True)
class RuleExceptionRecord:
    exception_id: str
    rule_id: str
    session_id: str
    occurrence_date: str
    entry_index: int
    action: Literal["skip", "override"]
    override: dict[str, Any] | None
    created_at: str


class VersionConflictError(RuntimeError):
    """Levantada quando a agenda mudou entre a geração e a confirmação da proposta."""


class ProposalStateError(RuntimeError):
    """Levantada quando a proposta já foi confirmada ou rejeitada."""


class VezoStore:
    """Repositório SQLite para o MVP do Vezo (TASK-F4-02 / TASK-F4-05)."""

    def __init__(
        self,
        db_path: str | Path = "data/vezo.db",
        *,
        blob_sync: AzureBlobSqliteSync | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self._schema_initialized = False
        self._lock = threading.RLock()
        self._blob_sync = blob_sync
        self._remote_restored = blob_sync is None

    def restore_from_remote(self) -> bool:
        """Restaura `vezo.db` do Azure Blob (idempotente, 1x por inicialização)."""
        with self._lock:
            if self._blob_sync is None or self._remote_restored:
                return False
            restored = self._blob_sync.restore_if_exists(self.db_path)
            self._remote_restored = True
            if restored:
                self._schema_initialized = False
            return restored

    def flush_to_remote(self) -> bool:
        """Força envio do snapshot atual para o Azure Blob (ex.: shutdown gracioso)."""
        with self._lock:
            if self._blob_sync is None or not self.db_path.is_file():
                return False
            return self._blob_sync.push_file_snapshot(self.db_path)

    def has_remote_persistence(self) -> bool:
        return self._blob_sync is not None

    def is_remote_persistence_healthy(self) -> bool:
        return self._blob_sync is not None and self._blob_sync.is_healthy

    @contextmanager
    def _connect(self, *, ensure_schema: bool = True) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._blob_sync is not None and not self._remote_restored:
                self.restore_from_remote()
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 15000;")
            conn.execute("PRAGMA journal_mode = DELETE;")
            conn.execute("PRAGMA synchronous = FULL;")
            try:
                if ensure_schema and not self._schema_initialized:
                    self._init_schema_on_conn(conn)
                    self._schema_initialized = True
                changes_before = conn.total_changes
                yield conn
                conn.commit()
                if self._blob_sync is not None and conn.total_changes > changes_before:
                    self._blob_sync.push_connection_snapshot(conn, self.db_path)
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema_on_conn(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
                CREATE TABLE IF NOT EXISTS sessions (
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

                CREATE TABLE IF NOT EXISTS schedule_items (
                    item_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    start_iso TEXT NOT NULL,
                    end_iso TEXT NOT NULL,
                    label TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    fixed INTEGER NOT NULL DEFAULT 1,
                    modality TEXT NOT NULL DEFAULT 'presencial',
                    allow_overlap INTEGER NOT NULL DEFAULT 0,
                    goal_id TEXT,
                    buffer_before_minutes INTEGER NOT NULL DEFAULT 0,
                    buffer_after_minutes INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_schedule_items_session
                    ON schedule_items(session_id, start_iso);

                CREATE TABLE IF NOT EXISTS study_goals (
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    goal_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL,
                    deadline_iso TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 3,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (session_id, goal_id)
                );

                CREATE INDEX IF NOT EXISTS idx_study_goals_session
                    ON study_goals(session_id, deadline_iso);

                CREATE TABLE IF NOT EXISTS proposals (
                    proposal_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    proposal_type TEXT NOT NULL,
                    base_version INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_proposals_session
                    ON proposals(session_id, created_at);

                CREATE TABLE IF NOT EXISTS chat_messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_chat_messages_session
                    ON chat_messages(session_id, created_at);

                CREATE TABLE IF NOT EXISTS schedule_rules (
                    rule_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    label TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    fixed INTEGER NOT NULL DEFAULT 1,
                    allow_overlap INTEGER NOT NULL DEFAULT 0,
                    start_date TEXT NOT NULL,
                    until_date TEXT,
                    day_entries_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_schedule_rules_session
                    ON schedule_rules(session_id);

                CREATE TABLE IF NOT EXISTS schedule_rule_exceptions (
                    exception_id TEXT PRIMARY KEY,
                    rule_id TEXT NOT NULL REFERENCES schedule_rules(rule_id) ON DELETE CASCADE,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    occurrence_date TEXT NOT NULL,
                    entry_index INTEGER NOT NULL DEFAULT 0,
                    action TEXT NOT NULL,
                    override_json TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(rule_id, occurrence_date, entry_index)
                );

                CREATE INDEX IF NOT EXISTS idx_schedule_rule_exceptions_session_rule
                    ON schedule_rule_exceptions(session_id, rule_id);

                CREATE TABLE IF NOT EXISTS session_tokens (
                    token_hash TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    device_label TEXT NOT NULL DEFAULT 'Dispositivo',
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_session_tokens_session
                    ON session_tokens(session_id);

                CREATE TABLE IF NOT EXISTS pairing_codes (
                    code_hash TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_pairing_codes_session
                    ON pairing_codes(session_id);
                """
        )
        # Backfill idempotente para bancos legados (Fase 6A — Multiplataforma).
        conn.execute(
            """
            INSERT OR IGNORE INTO session_tokens (
                token_hash, session_id, device_label, created_at, last_used_at
            )
            SELECT token_hash, session_id, 'Dispositivo principal', created_at, updated_at
            FROM sessions
            WHERE token_hash IS NOT NULL
              AND token_hash NOT LIKE 'revoked:%'
            """
        )
        # Migração idempotente para bancos SQLite existentes (TASK-F1-08).
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(schedule_items)").fetchall()
        }
        if "modality" not in columns:
            conn.execute(
                "ALTER TABLE schedule_items ADD COLUMN modality TEXT NOT NULL DEFAULT 'presencial'"
            )
        if "allow_overlap" not in columns:
            conn.execute(
                "ALTER TABLE schedule_items ADD COLUMN allow_overlap INTEGER NOT NULL DEFAULT 0"
            )

    def ping(self) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> SessionRecord:
        prefs = SessionPreferences(
            timezone=row["timezone"],
            sleep_start=time.fromisoformat(row["sleep_start"]),
            sleep_end=time.fromisoformat(row["sleep_end"]),
            buffer_minutes=int(row["buffer_minutes"]),
            max_block_minutes=int(row["max_block_minutes"]),
            min_block_minutes=int(row["min_block_minutes"]),
            consent_accepted=bool(row["consent_accepted"]),
            consent_timestamp=row["consent_timestamp"],
        )
        return SessionRecord(
            session_id=row["session_id"],
            schedule_version=int(row["schedule_version"]),
            preferences=prefs,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> ScheduleItemResponse:
        keys = row.keys()
        raw_modality = (
            row["modality"] if "modality" in keys and row["modality"] else "presencial"
        )
        modality = cast(ScheduleModality, raw_modality)
        allow_overlap = bool(row["allow_overlap"]) if "allow_overlap" in keys else False
        return ScheduleItemResponse(
            item_id=row["item_id"],
            start=datetime.fromisoformat(row["start_iso"]),
            end=datetime.fromisoformat(row["end_iso"]),
            label=row["label"],
            kind=row["kind"],
            fixed=bool(row["fixed"]),
            modality=modality,
            allow_overlap=allow_overlap,
            goal_id=row["goal_id"],
            buffer_before_minutes=int(row["buffer_before_minutes"]),
            buffer_after_minutes=int(row["buffer_after_minutes"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_proposal(row: sqlite3.Row) -> ProposalRecord:
        return ProposalRecord(
            proposal_id=row["proposal_id"],
            session_id=row["session_id"],
            proposal_type=row["proposal_type"],
            base_version=int(row["base_version"]),
            status=row["status"],
            payload=json.loads(row["payload_json"]),
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )

    @staticmethod
    def _row_to_rule(row: sqlite3.Row) -> ScheduleRuleResponse:
        raw_entries = json.loads(row["day_entries_json"])
        entries = [RecurrenceDayEntry.model_validate(e) for e in raw_entries]
        return ScheduleRuleResponse(
            rule_id=row["rule_id"],
            label=row["label"],
            kind=row["kind"],
            fixed=bool(row["fixed"]),
            allow_overlap=bool(row["allow_overlap"]),
            start_date=date.fromisoformat(row["start_date"]),
            until_date=(
                date.fromisoformat(row["until_date"]) if row["until_date"] else None
            ),
            day_entries=entries,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_rule_exception(row: sqlite3.Row) -> RuleExceptionRecord:
        raw_override = row["override_json"]
        override = json.loads(raw_override) if raw_override else None
        action = cast(Literal["skip", "override"], row["action"])
        return RuleExceptionRecord(
            exception_id=row["exception_id"],
            rule_id=row["rule_id"],
            session_id=row["session_id"],
            occurrence_date=row["occurrence_date"],
            entry_index=int(row["entry_index"]),
            action=action,
            override=override,
            created_at=row["created_at"],
        )

    # --- SESSÕES, DISPOSITIVOS & PREFERÊNCIAS ---

    def create_session(
        self,
        payload: SessionCreateRequest | None = None,
        *,
        device_label: str = "Dispositivo principal",
        now: datetime | None = None,
    ) -> tuple[SessionRecord, str]:
        req = payload or SessionCreateRequest(consent_accepted=True)
        session_id = f"sess-{uuid4().hex}"
        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(raw_token)
        now_iso = _now_iso(now)
        consent_ts = now_iso if req.consent_accepted else None
        clean_label = (device_label or "").strip()[:80] or "Dispositivo principal"

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, token_hash, schedule_version, timezone,
                    sleep_start, sleep_end, buffer_minutes, max_block_minutes,
                    min_block_minutes, consent_accepted, consent_timestamp,
                    created_at, updated_at
                ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    token_hash,
                    req.timezone,
                    req.sleep_start.isoformat(),
                    req.sleep_end.isoformat(),
                    req.buffer_minutes,
                    req.max_block_minutes,
                    req.min_block_minutes,
                    int(req.consent_accepted),
                    consent_ts,
                    now_iso,
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT INTO session_tokens (
                    token_hash, session_id, device_label, created_at, last_used_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (token_hash, session_id, clean_label, now_iso, now_iso),
            )
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_session(row), raw_token

    def get_session_by_token(self, raw_token: str) -> SessionRecord | None:
        if not raw_token:
            return None
        token_hash = hash_session_token(raw_token)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT s.*
                FROM sessions s
                JOIN session_tokens t ON t.session_id = s.session_id
                WHERE t.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
        return self._row_to_session(row) if row else None

    def touch_session_token_if_stale(
        self,
        token_hash: str,
        *,
        min_interval_seconds: int = 300,
        now: datetime | None = None,
    ) -> bool:
        """Atualiza `last_used_at` somente se obsoleto, evitando fsync em cada GET."""
        if not token_hash:
            return False
        current = (now or datetime.now(UTC)).astimezone(UTC)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT last_used_at FROM session_tokens WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return False
            try:
                last_used = datetime.fromisoformat(row["last_used_at"]).astimezone(UTC)
            except ValueError:
                last_used = datetime.fromtimestamp(0, UTC)
            if (current - last_used).total_seconds() < min_interval_seconds:
                return False
            conn.execute(
                "UPDATE session_tokens SET last_used_at = ? WHERE token_hash = ?",
                (_now_iso(current), token_hash),
            )
        return True

    def create_pairing_code(
        self,
        session_id: str,
        *,
        ttl_seconds: int = 300,
        now: datetime | None = None,
    ) -> tuple[str, str]:
        """Gera código curto único `XXXX-XXXX-XXXX` com TTL e invalida códigos anteriores."""
        current = (now or datetime.now(UTC)).astimezone(UTC)
        now_iso = _now_iso(current)
        expires_iso = _now_iso(current + timedelta(seconds=ttl_seconds))
        raw_chars = "".join(
            secrets.choice(PAIRING_ALPHABET) for _ in range(PAIRING_CODE_LENGTH)
        )
        formatted = f"{raw_chars[0:4]}-{raw_chars[4:8]}-{raw_chars[8:12]}"
        code_hash = hash_pairing_code(raw_chars)

        with self._connect() as conn:
            conn.execute(
                """
                DELETE FROM pairing_codes
                WHERE expires_at <= ? OR used_at IS NOT NULL OR session_id = ?
                """,
                (now_iso, session_id),
            )
            conn.execute(
                """
                INSERT INTO pairing_codes (
                    code_hash, session_id, expires_at, used_at, created_at
                ) VALUES (?, ?, ?, NULL, ?)
                """,
                (code_hash, session_id, expires_iso, now_iso),
            )
        return formatted, expires_iso

    def redeem_pairing_code(
        self,
        raw_code: str,
        *,
        device_label: str = "Dispositivo conectado",
        now: datetime | None = None,
    ) -> tuple[SessionRecord, str] | None:
        """Consome código atomicamente e emite token exclusivo para o novo dispositivo."""
        normalized = normalize_pairing_code(raw_code)
        if len(normalized) != PAIRING_CODE_LENGTH:
            return None
        code_hash = hash_pairing_code(normalized)
        current = (now or datetime.now(UTC)).astimezone(UTC)
        now_iso = _now_iso(current)
        clean_label = (device_label or "").strip()[:80] or "Dispositivo conectado"

        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE pairing_codes
                SET used_at = ?
                WHERE code_hash = ? AND used_at IS NULL AND expires_at > ?
                """,
                (now_iso, code_hash, now_iso),
            )
            if cur.rowcount != 1:
                return None

            code_row = conn.execute(
                "SELECT session_id FROM pairing_codes WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            if code_row is None:
                return None

            sess_row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?",
                (code_row["session_id"],),
            ).fetchone()
            if sess_row is None or not bool(sess_row["consent_accepted"]):
                return None

            raw_token = secrets.token_urlsafe(32)
            token_hash = hash_session_token(raw_token)
            conn.execute(
                """
                INSERT INTO session_tokens (
                    token_hash, session_id, device_label, created_at, last_used_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (token_hash, sess_row["session_id"], clean_label, now_iso, now_iso),
            )
        return self._row_to_session(sess_row), raw_token

    def list_session_devices(
        self,
        session_id: str,
        *,
        current_token_hash: str | None = None,
    ) -> list[dict[str, Any]]:
        """Lista dispositivos ativos expondo apenas prefixo de 12 chars do hash (sem segredos)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT token_hash, device_label, created_at, last_used_at
                FROM session_tokens
                WHERE session_id = ?
                ORDER BY created_at ASC, token_hash ASC
                """,
                (session_id,),
            ).fetchall()
        devices: list[dict[str, Any]] = []
        for row in rows:
            th = str(row["token_hash"])
            is_current = current_token_hash is not None and secrets.compare_digest(
                th, current_token_hash
            )
            devices.append(
                {
                    "device_id": th[:12],
                    "device_label": row["device_label"],
                    "created_at": row["created_at"],
                    "last_used_at": row["last_used_at"],
                    "is_current": is_current,
                }
            )
        return devices

    def revoke_single_token(self, session_id: str, raw_token: str) -> bool:
        """Desconecta apenas o dispositivo atual sem apagar a sessão nem outros dispositivos."""
        if not raw_token:
            return False
        token_hash = hash_session_token(raw_token)
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM session_tokens WHERE session_id = ? AND token_hash = ?",
                (session_id, token_hash),
            )
            if cur.rowcount == 0:
                return False
            # Evita ressurreição do token revogado em futuro backfill idempotente.
            conn.execute(
                """
                UPDATE sessions
                SET token_hash = ?
                WHERE session_id = ? AND token_hash = ?
                """,
                (f"revoked:{uuid4().hex}", session_id, token_hash),
            )
        return True

    def revoke_other_tokens(self, session_id: str, raw_token: str) -> int:
        """Desconecta todos os outros dispositivos da sessão, mantendo apenas o atual."""
        if not raw_token:
            return 0
        token_hash = hash_session_token(raw_token)
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM session_tokens WHERE session_id = ? AND token_hash != ?",
                (session_id, token_hash),
            )
            # Mantém sessions.token_hash apontando para o token sobrevivente (sem ressurreição).
            conn.execute(
                """
                UPDATE sessions
                SET token_hash = ?
                WHERE session_id = ? AND token_hash != ?
                """,
                (token_hash, session_id, token_hash),
            )
        return int(cur.rowcount)

    def get_session_by_id(self, session_id: str) -> SessionRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        return self._row_to_session(row) if row else None

    def update_preferences(
        self, session_id: str, prefs: SessionPreferences, *, bump_version: bool = True
    ) -> SessionRecord:
        now = _now_iso()
        consent_ts = prefs.consent_timestamp or (
            now if prefs.consent_accepted else None
        )
        version_expr = "schedule_version + 1" if bump_version else "schedule_version"
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE sessions
                SET timezone = ?, sleep_start = ?, sleep_end = ?,
                    buffer_minutes = ?, max_block_minutes = ?, min_block_minutes = ?,
                    consent_accepted = ?, consent_timestamp = ?,
                    schedule_version = {version_expr}, updated_at = ?
                WHERE session_id = ?
                """,
                (
                    prefs.timezone,
                    prefs.sleep_start.isoformat(),
                    prefs.sleep_end.isoformat(),
                    prefs.buffer_minutes,
                    prefs.max_block_minutes,
                    prefs.min_block_minutes,
                    int(prefs.consent_accepted),
                    consent_ts,
                    now,
                    session_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_session(row)

    def delete_session(self, session_id: str) -> bool:
        """Remove a sessão e todos os registros vinculados via ON DELETE CASCADE."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM sessions WHERE session_id = ?",
                (session_id,),
            )
        return cur.rowcount > 0

    # --- CRUD DE AGENDA ---

    def list_schedule_items(self, session_id: str) -> list[ScheduleItemResponse]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM schedule_items
                WHERE session_id = ?
                ORDER BY start_iso ASC, end_iso ASC, item_id ASC
                """,
                (session_id,),
            ).fetchall()
        items = [self._row_to_item(r) for r in rows]
        items.sort(key=lambda i: (i.start.timestamp(), i.end.timestamp(), i.item_id))
        return items

    def get_schedule_item(
        self, session_id: str, item_id: str
    ) -> ScheduleItemResponse | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM schedule_items WHERE session_id = ? AND item_id = ?",
                (session_id, item_id),
            ).fetchone()
        return self._row_to_item(row) if row else None

    def create_schedule_item(
        self, session_id: str, payload: ScheduleItemCreate
    ) -> ScheduleItemResponse:
        item_id = f"itm-{uuid4().hex[:12]}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_items (
                    item_id, session_id, start_iso, end_iso, label, kind,
                    fixed, modality, allow_overlap, goal_id,
                    buffer_before_minutes, buffer_after_minutes,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    session_id,
                    payload.start.isoformat(),
                    payload.end.isoformat(),
                    payload.label,
                    payload.kind,
                    int(payload.fixed),
                    payload.modality,
                    int(payload.allow_overlap),
                    payload.goal_id,
                    payload.buffer_before_minutes,
                    payload.buffer_after_minutes,
                    now,
                    now,
                ),
            )
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
            row = conn.execute(
                "SELECT * FROM schedule_items WHERE item_id = ?", (item_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_item(row)

    def update_schedule_item(
        self,
        session_id: str,
        item_id: str,
        updated: ScheduleItemCreate,
    ) -> ScheduleItemResponse | None:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE schedule_items
                SET start_iso = ?, end_iso = ?, label = ?, kind = ?, fixed = ?,
                    modality = ?, allow_overlap = ?, goal_id = ?,
                    buffer_before_minutes = ?, buffer_after_minutes = ?,
                    updated_at = ?
                WHERE session_id = ? AND item_id = ?
                """,
                (
                    updated.start.isoformat(),
                    updated.end.isoformat(),
                    updated.label,
                    updated.kind,
                    int(updated.fixed),
                    updated.modality,
                    int(updated.allow_overlap),
                    updated.goal_id,
                    updated.buffer_before_minutes,
                    updated.buffer_after_minutes,
                    now,
                    session_id,
                    item_id,
                ),
            )
            if cur.rowcount == 0:
                return None
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
            row = conn.execute(
                "SELECT * FROM schedule_items WHERE item_id = ?", (item_id,)
            ).fetchone()
        return self._row_to_item(row) if row else None

    def delete_schedule_item(self, session_id: str, item_id: str) -> bool:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM schedule_items WHERE session_id = ? AND item_id = ?",
                (session_id, item_id),
            )
            if cur.rowcount == 0:
                return False
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
        return True

    # --- REGRAS RECORRENTES & EXCEÇÕES (FASE 2) ---

    def list_schedule_rules(self, session_id: str) -> list[ScheduleRuleResponse]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM schedule_rules
                WHERE session_id = ?
                ORDER BY created_at ASC, rule_id ASC
                """,
                (session_id,),
            ).fetchall()
        return [self._row_to_rule(r) for r in rows]

    def get_schedule_rule(
        self, session_id: str, rule_id: str
    ) -> ScheduleRuleResponse | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM schedule_rules WHERE session_id = ? AND rule_id = ?",
                (session_id, rule_id),
            ).fetchone()
        return self._row_to_rule(row) if row else None

    def create_schedule_rule(
        self,
        session_id: str,
        payload: ScheduleRuleCreate,
        *,
        effective_start_date: date | None = None,
    ) -> ScheduleRuleResponse:
        rule_id = f"rul-{uuid4().hex[:12]}"
        now = _now_iso()
        start_dt = (
            payload.start_date or effective_start_date or datetime.now(UTC).date()
        )
        entries_json = json.dumps(
            [e.model_dump(mode="json") for e in payload.day_entries],
            ensure_ascii=False,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_rules (
                    rule_id, session_id, label, kind, fixed, allow_overlap,
                    start_date, until_date, day_entries_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rule_id,
                    session_id,
                    payload.label,
                    payload.kind,
                    int(payload.fixed),
                    int(payload.allow_overlap),
                    start_dt.isoformat(),
                    payload.until_date.isoformat() if payload.until_date else None,
                    entries_json,
                    now,
                    now,
                ),
            )
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
            row = conn.execute(
                "SELECT * FROM schedule_rules WHERE rule_id = ?", (rule_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_rule(row)

    def update_schedule_rule(
        self,
        session_id: str,
        rule_id: str,
        updated: ScheduleRuleCreate,
        *,
        effective_start_date: date | None = None,
    ) -> ScheduleRuleResponse | None:
        now = _now_iso()
        start_dt = (
            updated.start_date or effective_start_date or datetime.now(UTC).date()
        )
        entries_json = json.dumps(
            [e.model_dump(mode="json") for e in updated.day_entries],
            ensure_ascii=False,
        )
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE schedule_rules
                SET label = ?, kind = ?, fixed = ?, allow_overlap = ?,
                    start_date = ?, until_date = ?, day_entries_json = ?,
                    updated_at = ?
                WHERE session_id = ? AND rule_id = ?
                """,
                (
                    updated.label,
                    updated.kind,
                    int(updated.fixed),
                    int(updated.allow_overlap),
                    start_dt.isoformat(),
                    updated.until_date.isoformat() if updated.until_date else None,
                    entries_json,
                    now,
                    session_id,
                    rule_id,
                ),
            )
            if cur.rowcount == 0:
                return None
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
            row = conn.execute(
                "SELECT * FROM schedule_rules WHERE rule_id = ?", (rule_id,)
            ).fetchone()
        return self._row_to_rule(row) if row else None

    def delete_schedule_rule(self, session_id: str, rule_id: str) -> bool:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM schedule_rules WHERE session_id = ? AND rule_id = ?",
                (session_id, rule_id),
            )
            if cur.rowcount == 0:
                return False
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
        return True

    def list_rule_exceptions(
        self, session_id: str, rule_id: str | None = None
    ) -> list[RuleExceptionRecord]:
        with self._connect() as conn:
            if rule_id is not None:
                rows = conn.execute(
                    """
                    SELECT * FROM schedule_rule_exceptions
                    WHERE session_id = ? AND rule_id = ?
                    ORDER BY occurrence_date ASC, entry_index ASC
                    """,
                    (session_id, rule_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM schedule_rule_exceptions
                    WHERE session_id = ?
                    ORDER BY occurrence_date ASC, entry_index ASC
                    """,
                    (session_id,),
                ).fetchall()
        return [self._row_to_rule_exception(r) for r in rows]

    def upsert_rule_exception(
        self,
        *,
        session_id: str,
        rule_id: str,
        occurrence_date: str,
        entry_index: int,
        action: Literal["skip", "override"],
        override: dict[str, Any] | None = None,
    ) -> RuleExceptionRecord:
        exception_id = f"exc-{uuid4().hex[:12]}"
        now = _now_iso()
        override_json = (
            json.dumps(override, ensure_ascii=False) if override is not None else None
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_rule_exceptions (
                    exception_id, rule_id, session_id, occurrence_date,
                    entry_index, action, override_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id, occurrence_date, entry_index) DO UPDATE SET
                    action = excluded.action,
                    override_json = excluded.override_json,
                    created_at = excluded.created_at
                """,
                (
                    exception_id,
                    rule_id,
                    session_id,
                    occurrence_date,
                    entry_index,
                    action,
                    override_json,
                    now,
                ),
            )
            conn.execute(
                "UPDATE sessions SET schedule_version = schedule_version + 1, updated_at = ? WHERE session_id = ?",
                (now, session_id),
            )
            row = conn.execute(
                """
                SELECT * FROM schedule_rule_exceptions
                WHERE session_id = ? AND rule_id = ?
                  AND occurrence_date = ? AND entry_index = ?
                """,
                (session_id, rule_id, occurrence_date, entry_index),
            ).fetchone()
        assert row is not None
        return self._row_to_rule_exception(row)

    # --- METAS DE ESTUDO PERSISTENTES (TASK-F1-07 / TASK-F1-09) ---

    @staticmethod
    def _row_to_goal(row: sqlite3.Row) -> StudyGoal:
        return StudyGoal(
            goal_id=row["goal_id"],
            title=row["title"],
            duration_minutes=int(row["duration_minutes"]),
            deadline=datetime.fromisoformat(row["deadline_iso"]),
            priority=int(row["priority"]),
        )

    def list_study_goals(self, session_id: str) -> list[StudyGoal]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM study_goals
                WHERE session_id = ?
                ORDER BY deadline_iso ASC, priority DESC, goal_id ASC
                """,
                (session_id,),
            ).fetchall()
        goals = [self._row_to_goal(r) for r in rows]
        goals.sort(key=lambda g: (g.deadline.timestamp(), -g.priority, g.goal_id))
        return goals

    def upsert_study_goal(self, session_id: str, goal: StudyGoal) -> StudyGoal:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO study_goals (
                    session_id, goal_id, title, duration_minutes,
                    deadline_iso, priority, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, goal_id) DO UPDATE SET
                    title = excluded.title,
                    duration_minutes = excluded.duration_minutes,
                    deadline_iso = excluded.deadline_iso,
                    priority = excluded.priority,
                    updated_at = excluded.updated_at
                """,
                (
                    session_id,
                    goal.goal_id,
                    goal.title,
                    goal.duration_minutes,
                    goal.deadline.isoformat(),
                    goal.priority,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM study_goals WHERE session_id = ? AND goal_id = ?",
                (session_id, goal.goal_id),
            ).fetchone()
        assert row is not None
        return self._row_to_goal(row)

    def delete_study_goal(self, session_id: str, goal_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM study_goals WHERE session_id = ? AND goal_id = ?",
                (session_id, goal_id),
            )
        return cur.rowcount > 0

    # --- PROPOSTAS & CONFIRMAÇÃO TRANSACIONAL ---

    def create_proposal(
        self,
        *,
        session_id: str,
        proposal_type: str,
        base_version: int,
        payload: dict[str, Any],
    ) -> ProposalRecord:
        proposal_id = f"prop-{uuid4().hex[:12]}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO proposals (
                    proposal_id, session_id, proposal_type, base_version,
                    status, payload_json, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, 'pending', ?, ?, NULL)
                """,
                (
                    proposal_id,
                    session_id,
                    proposal_type,
                    base_version,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_proposal(row)

    def get_proposal(self, session_id: str, proposal_id: str) -> ProposalRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM proposals WHERE session_id = ? AND proposal_id = ?",
                (session_id, proposal_id),
            ).fetchone()
        return self._row_to_proposal(row) if row else None

    def confirm_proposal(
        self,
        *,
        session_id: str,
        proposal_id: str,
        blocks: list[ProposedBlock],
        replace_flexible_in_horizon: tuple[float, float] | None = None,
        disruptions_to_add: list[ScheduleSlot] | None = None,
    ) -> tuple[int, int]:
        """Aplica blocos confirmados atomicamente validando versão da agenda."""
        now = _now_iso()
        with self._connect() as conn:
            sess_row = conn.execute(
                "SELECT schedule_version FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            prop_row = conn.execute(
                "SELECT status, base_version FROM proposals WHERE session_id = ? AND proposal_id = ?",
                (session_id, proposal_id),
            ).fetchone()
            if sess_row is None or prop_row is None:
                raise KeyError("Proposta não encontrada")
            if prop_row["status"] != "pending":
                raise ProposalStateError(
                    f"Proposta já resolvida com status '{prop_row['status']}'."
                )
            current_version = int(sess_row["schedule_version"])
            base_version = int(prop_row["base_version"])
            if current_version != base_version:
                raise VersionConflictError(
                    "Conflito de versão: a agenda foi modificada após a geração "
                    "desta proposta. Gere uma nova proposta antes de confirmar."
                )

            if replace_flexible_in_horizon is not None:
                h_start, h_end = replace_flexible_in_horizon
                flex_rows = conn.execute(
                    """
                    SELECT item_id, start_iso, end_iso FROM schedule_items
                    WHERE session_id = ? AND fixed = 0 AND kind = 'study'
                    """,
                    (session_id,),
                ).fetchall()
                to_delete = [
                    r["item_id"]
                    for r in flex_rows
                    if datetime.fromisoformat(r["start_iso"]).timestamp() < h_end
                    and datetime.fromisoformat(r["end_iso"]).timestamp() > h_start
                ]
                for item_id in to_delete:
                    conn.execute(
                        "DELETE FROM schedule_items WHERE session_id = ? AND item_id = ?",
                        (session_id, item_id),
                    )

            for disruption in disruptions_to_add or []:
                if disruption.kind == "sleep":
                    continue
                conn.execute(
                    """
                    INSERT INTO schedule_items (
                        item_id, session_id, start_iso, end_iso, label, kind,
                        fixed, modality, allow_overlap, goal_id,
                        buffer_before_minutes, buffer_after_minutes,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, NULL, ?, ?, ?, ?)
                    """,
                    (
                        f"itm-{uuid4().hex[:12]}",
                        session_id,
                        disruption.start.isoformat(),
                        disruption.end.isoformat(),
                        disruption.label,
                        disruption.kind,
                        disruption.modality,
                        1 if disruption.allow_overlap else 0,
                        disruption.buffer_before_minutes,
                        disruption.buffer_after_minutes,
                        now,
                        now,
                    ),
                )

            for block in blocks:
                conn.execute(
                    """
                    INSERT INTO schedule_items (
                        item_id, session_id, start_iso, end_iso, label, kind,
                        fixed, goal_id, buffer_before_minutes, buffer_after_minutes,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'study', 0, ?, 0, 0, ?, ?)
                    """,
                    (
                        f"itm-{uuid4().hex[:12]}",
                        session_id,
                        block.start.isoformat(),
                        block.end.isoformat(),
                        block.title,
                        block.goal_id,
                        now,
                        now,
                    ),
                )

            new_version = current_version + 1
            conn.execute(
                "UPDATE proposals SET status = 'confirmed', resolved_at = ? WHERE proposal_id = ?",
                (now, proposal_id),
            )
            conn.execute(
                "UPDATE sessions SET schedule_version = ?, updated_at = ? WHERE session_id = ?",
                (new_version, now, session_id),
            )
            count_row = conn.execute(
                "SELECT COUNT(*) AS total FROM schedule_items WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            total_items = int(count_row["total"]) if count_row else 0
        return new_version, total_items

    def confirm_import_proposal(
        self,
        *,
        session_id: str,
        proposal_id: str,
        operations: list[ScheduleImportOperationResponse],
    ) -> tuple[int, int, int, int, int]:
        """Aplica atomicamente operações de importação documental (add/update/remove)."""
        now = _now_iso()
        added = 0
        updated = 0
        removed = 0
        with self._connect() as conn:
            sess_row = conn.execute(
                "SELECT schedule_version FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            prop_row = conn.execute(
                "SELECT status, base_version, proposal_type FROM proposals WHERE session_id = ? AND proposal_id = ?",
                (session_id, proposal_id),
            ).fetchone()
            if sess_row is None or prop_row is None:
                raise KeyError("Proposta não encontrada")
            if prop_row["proposal_type"] != "document_import":
                raise ProposalStateError(
                    "Tipo de proposta incompatível com importação."
                )
            if prop_row["status"] != "pending":
                raise ProposalStateError(
                    f"Proposta já resolvida com status '{prop_row['status']}'."
                )
            current_version = int(sess_row["schedule_version"])
            base_version = int(prop_row["base_version"])
            if current_version != base_version:
                raise VersionConflictError(
                    "Conflito de versão: a agenda foi modificada após a extração "
                    "desta proposta. Extraia novamente antes de confirmar."
                )

            for op in operations:
                if op.action == "add" and op.item is not None:
                    item = op.item
                    conn.execute(
                        """
                        INSERT INTO schedule_items (
                            item_id, session_id, start_iso, end_iso, label, kind,
                            fixed, modality, allow_overlap, goal_id,
                            buffer_before_minutes, buffer_after_minutes,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"itm-{uuid4().hex[:12]}",
                            session_id,
                            item.start.isoformat(),
                            item.end.isoformat(),
                            item.label,
                            item.kind,
                            1 if item.fixed else 0,
                            item.modality,
                            1 if item.allow_overlap else 0,
                            item.goal_id,
                            item.buffer_before_minutes,
                            item.buffer_after_minutes,
                            now,
                            now,
                        ),
                    )
                    added += 1
                elif (
                    op.action == "update"
                    and op.target_item_id is not None
                    and op.item is not None
                ):
                    item = op.item
                    cur = conn.execute(
                        """
                        UPDATE schedule_items
                        SET start_iso = ?, end_iso = ?, label = ?, kind = ?,
                            fixed = ?, modality = ?, allow_overlap = ?, goal_id = ?,
                            buffer_before_minutes = ?, buffer_after_minutes = ?,
                            updated_at = ?
                        WHERE session_id = ? AND item_id = ? AND kind != 'sleep'
                        """,
                        (
                            item.start.isoformat(),
                            item.end.isoformat(),
                            item.label,
                            item.kind,
                            1 if item.fixed else 0,
                            item.modality,
                            1 if item.allow_overlap else 0,
                            item.goal_id,
                            item.buffer_before_minutes,
                            item.buffer_after_minutes,
                            now,
                            session_id,
                            op.target_item_id,
                        ),
                    )
                    if cur.rowcount > 0:
                        updated += 1
                elif op.action == "remove" and op.target_item_id is not None:
                    cur = conn.execute(
                        """
                        DELETE FROM schedule_items
                        WHERE session_id = ? AND item_id = ? AND kind != 'sleep'
                        """,
                        (session_id, op.target_item_id),
                    )
                    if cur.rowcount > 0:
                        removed += 1

            new_version = current_version + 1
            conn.execute(
                "UPDATE proposals SET status = 'confirmed', resolved_at = ? WHERE proposal_id = ?",
                (now, proposal_id),
            )
            conn.execute(
                "UPDATE sessions SET schedule_version = ?, updated_at = ? WHERE session_id = ?",
                (new_version, now, session_id),
            )
            count_row = conn.execute(
                "SELECT COUNT(*) AS total FROM schedule_items WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            total_items = int(count_row["total"]) if count_row else 0
        return new_version, added, updated, removed, total_items

    def reject_proposal(self, *, session_id: str, proposal_id: str) -> tuple[int, int]:
        """Marca proposta como rejeitada preservando integralmente a agenda atual."""
        now = _now_iso()
        with self._connect() as conn:
            sess_row = conn.execute(
                "SELECT schedule_version FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            prop_row = conn.execute(
                "SELECT status FROM proposals WHERE session_id = ? AND proposal_id = ?",
                (session_id, proposal_id),
            ).fetchone()
            if sess_row is None or prop_row is None:
                raise KeyError("Proposta não encontrada")
            if prop_row["status"] != "pending":
                raise ProposalStateError(
                    f"Proposta já resolvida com status '{prop_row['status']}'."
                )
            conn.execute(
                "UPDATE proposals SET status = 'rejected', resolved_at = ? WHERE proposal_id = ?",
                (now, proposal_id),
            )
            count_row = conn.execute(
                "SELECT COUNT(*) AS total FROM schedule_items WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            total_items = int(count_row["total"]) if count_row else 0
            version = int(sess_row["schedule_version"])
        return version, total_items

    # --- HISTÓRICO DE CHAT ---

    def append_chat_message(
        self,
        *,
        session_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        message_id = f"msg-{uuid4().hex[:12]}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_messages (
                    message_id, session_id, role, content, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    session_id,
                    role,
                    content,
                    json.dumps(metadata or {}, ensure_ascii=False),
                    now,
                ),
            )
        return message_id

    def list_chat_history(self, session_id: str) -> list[ChatHistoryMessage]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM chat_messages
                WHERE session_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (session_id,),
            ).fetchall()
        messages: list[ChatHistoryMessage] = []
        for row in rows:
            meta = json.loads(row["metadata_json"])
            raw_citations = meta.get("citations", [])
            citations = [CitationItem.model_validate(c) for c in raw_citations]
            messages.append(
                ChatHistoryMessage(
                    message_id=row["message_id"],
                    role=row["role"],
                    content=row["content"],
                    abstained=meta.get("abstained"),
                    proposal_id=meta.get("proposal_id"),
                    citations=citations,
                    created_at=row["created_at"],
                )
            )
        return messages
