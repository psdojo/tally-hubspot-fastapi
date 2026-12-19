"""SQLite-backed idempotency and failure-tracking store."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class EventClaim:
    """Result of attempting to claim a Tally webhook event for processing."""

    state: str  # "claimed" | "duplicate_completed" | "in_progress"
    hubspot_action: str | None = None
    hubspot_contact_id: str | None = None


@dataclass(frozen=True)
class FailedEvent:
    """A failed webhook event persisted for operational inspection."""

    event_id: str
    submission_id: str | None
    error_message: str | None
    attempts: int
    updated_at: str


class EventStore:
    """Durable SQLite store for webhook idempotency and failure tracking."""

    def __init__(self, database_path: str = "data/events.db") -> None:
        self._database_path = database_path
        self._lock = threading.Lock()
        self._memory_conn: sqlite3.Connection | None = None

        if database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        else:
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)

        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._memory_conn is not None:
                self._memory_conn.row_factory = sqlite3.Row
                try:
                    yield self._memory_conn
                    self._memory_conn.commit()
                except Exception:
                    self._memory_conn.rollback()
                    raise
                return

            conn = sqlite3.connect(self._database_path, timeout=5.0)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_events (
                    event_id TEXT PRIMARY KEY,
                    submission_id TEXT,
                    status TEXT NOT NULL,
                    hubspot_contact_id TEXT,
                    hubspot_action TEXT,
                    error_message TEXT,
                    attempts INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_webhook_events_status
                ON webhook_events(status)
                """
            )

            # Older versions stored raw payloads for a replay CLI. Replay was
            # removed because Tally retries failed deliveries; clear any
            # remaining customer data so the database stays PII-minimal.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(webhook_events)")}
            if "payload_json" in columns:
                conn.execute(
                    "UPDATE webhook_events SET payload_json = NULL WHERE payload_json IS NOT NULL"
                )

    def claim_event(self, event_id: str, submission_id: str | None = None) -> EventClaim:
        """Claim an event ID for processing, or report duplicate/in-progress status."""
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT status, hubspot_action, hubspot_contact_id
                FROM webhook_events
                WHERE event_id = ?
                """,
                (event_id,),
            ).fetchone()

            if row is None:
                conn.execute(
                    """
                    INSERT INTO webhook_events (
                        event_id, submission_id, status, attempts, created_at, updated_at
                    ) VALUES (?, ?, 'processing', 1, ?, ?)
                    """,
                    (event_id, submission_id, now, now),
                )
                return EventClaim(state="claimed")

            status = row["status"]
            if status == "completed":
                return EventClaim(
                    state="duplicate_completed",
                    hubspot_action=row["hubspot_action"],
                    hubspot_contact_id=row["hubspot_contact_id"],
                )
            if status == "processing":
                return EventClaim(state="in_progress")

            # A previous attempt failed. Tally retries failed deliveries, so
            # allow the same event to be reclaimed on the next delivery.
            conn.execute(
                """
                UPDATE webhook_events
                SET status = 'processing',
                    submission_id = COALESCE(?, submission_id),
                    attempts = attempts + 1,
                    updated_at = ?
                WHERE event_id = ?
                """,
                (submission_id, now, event_id),
            )
            return EventClaim(state="claimed")

    def mark_completed(
        self,
        event_id: str,
        hubspot_action: str,
        hubspot_contact_id: str,
    ) -> None:
        """Mark an event as completed and clear any previous error."""
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE webhook_events
                SET status = 'completed',
                    hubspot_action = ?,
                    hubspot_contact_id = ?,
                    error_message = NULL,
                    updated_at = ?
                WHERE event_id = ?
                """,
                (hubspot_action, hubspot_contact_id, now, event_id),
            )

    def mark_failed(self, event_id: str, error_message: str) -> None:
        """Persist a failed event for inspection; raw payloads are not stored."""
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE webhook_events
                SET status = 'failed',
                    error_message = ?,
                    updated_at = ?
                WHERE event_id = ?
                """,
                (error_message[:500], now, event_id),
            )

    def is_ready(self) -> bool:
        """Verify that the SQLite database is reachable."""
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def list_failed_events(self, limit: int = 50) -> list[FailedEvent]:
        """Return failed events ordered from oldest to newest."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT event_id, submission_id, error_message, attempts, updated_at
                FROM webhook_events
                WHERE status = 'failed'
                ORDER BY updated_at ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [
            FailedEvent(
                event_id=row["event_id"],
                submission_id=row["submission_id"],
                error_message=row["error_message"],
                attempts=row["attempts"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]
