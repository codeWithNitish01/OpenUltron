"""Per-attempt model-call ledger — stored locally in SQLite.

One row per model call (agent tick, brute-force candidate, ...): attempt
number within a run, provider, model, prompt/completion/total tokens,
wall time, outcome (``ok``/``failed``) plus error class.

The ledger started life as an append-only JSONL file; it now lives in a
SQLite database (WAL journal, busy timeout) so filtered reads, ``LIMIT``
and per-run aggregates are answered by the database with indexes instead
of parsing the whole file on every call. ``path`` keeps its historical
meaning (the JSONL location): the database sits beside it, and a JSONL
file found on first open is imported once and renamed to ``*.migrated``.

Design mirrors :mod:`ultron.analytics`:
  * Local storage only — nothing leaves the machine.
  * Never log secrets: every stored value is screened through
    :func:`ultron.analytics.redaction.redact`; model/provider names that
    trip the PII filters are replaced with a 16-char hash.
  * One transaction per append, so a crash never loses an already
    committed attempt and never leaves a half-written row.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from ultron.analytics.redaction import hash_id, redact
from ultron.core.paths import get_data_dir

logger = logging.getLogger(__name__)

LEDGER_FILE_NAME = "attempt_ledger.jsonl"
MAX_MODELS_PER_TYPE = 3  # hard cap mirrored by the brute-force service

VALID_OUTCOMES = ("ok", "failed")
VALID_ERROR_CLASSES = (
    "network_error",
    "engine_unreachable",
    "model_not_found",
    "tool_timeout",
    "tool_error",
    "rate_limit",
    "auth_failure",
    "permission_denied",
    "validation_error",
    "config_error",
    "unknown_error",
)

#: Seconds a writer waits for another process's SQLite lock before giving up.
BUSY_TIMEOUT_SECONDS = 30.0
#: Suffix given to an imported JSONL file so it is never imported twice.
MIGRATED_SUFFIX = ".migrated"

_SQLITE_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
_MIGRATION_FLAG = "jsonl_migrated"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_type TEXT NOT NULL,
    created_at REAL NOT NULL,
    outcome TEXT NOT NULL,
    total_tokens INTEGER NOT NULL,
    wall_time_seconds REAL NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_run_task_created
    ON attempts (run_id, task_type, created_at);
CREATE INDEX IF NOT EXISTS idx_attempts_created
    ON attempts (created_at);
CREATE TABLE IF NOT EXISTS ledger_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# One row per attempt, newest first, then reversed in Python so callers keep
# the historical oldest-first ordering. The index on (run_id, task_type,
# created_at) serves the filtered variants.
_SELECT_ATTEMPTS = (
    "SELECT payload FROM attempts{where} ORDER BY created_at DESC, id DESC{limit}"
)

# GROUP BY replaces the old "scan everything, then aggregate in Python".
# The correlated subquery picks the run's task type from its oldest attempt,
# matching the previous first-entry-wins behaviour.
_SELECT_RUNS = """
SELECT g.run_id AS run_id,
       (SELECT f.task_type FROM attempts f
         WHERE f.run_id = g.run_id
         ORDER BY f.created_at ASC, f.id ASC LIMIT 1) AS task_type,
       COUNT(*) AS attempts,
       COALESCE(SUM(g.total_tokens), 0) AS total_tokens,
       COALESCE(SUM(g.wall_time_seconds), 0.0) AS wall_time_seconds,
       SUM(CASE WHEN g.outcome = 'ok' THEN 1 ELSE 0 END) AS ok,
       SUM(CASE WHEN g.outcome = 'ok' THEN 0 ELSE 1 END) AS failed,
       MIN(g.created_at) AS first_at,
       MAX(g.created_at) AS last_at
  FROM attempts g
 GROUP BY g.run_id
 ORDER BY first_at ASC
"""


@dataclass(slots=True)
class AttemptRecord:
    """One stored attempt; ``to_dict()`` is the persisted row shape."""

    run_id: str
    attempt: int
    task_type: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    wall_time_seconds: float
    outcome: str
    attempt_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    error_class: str | None = None
    snapshot_id: str | None = None
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        # An explicit ``attempt_id=None`` (callers pass it through from an
        # optional payload field) still means "generate one".
        if not self.attempt_id:
            self.attempt_id = uuid.uuid4().hex[:12]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "attempt": self.attempt,
            "task_type": self.task_type,
            "model": self.model,
            "provider": self.provider,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "wall_time_seconds": self.wall_time_seconds,
            "outcome": self.outcome,
            "attempt_id": self.attempt_id,
            "error_class": self.error_class,
            "snapshot_id": self.snapshot_id,
            "created_at": self.created_at,
        }


def _safe_name(value: str) -> str:
    """Return a store-safe rendering of a model/provider name.

    Values that look like PII (keys, paths, tokens …) are replaced with a
    hash so the ledger never leaks secrets; empty names become "unknown".
    """
    if not value or not isinstance(value, str):
        return "unknown"
    cleaned = redact({"name": value})
    if "name" in cleaned:
        return cleaned["name"]
    return f"hash:{hash_id(value)}"


def _sanitize(record: AttemptRecord) -> dict[str, Any]:
    data = record.to_dict()
    data["model"] = _safe_name(data["model"])
    data["provider"] = _safe_name(data["provider"])
    # Second layer: drop any string value that trips the PII/length guards,
    # keep every scalar as-is (redact never mangles numbers/bools).
    return redact(data)  # type: ignore[return-value]


def _database_path(path: Path) -> Path:
    """SQLite location for a ledger configured with *path*.

    The public path has always pointed at the JSONL file, so keep that
    contract and derive the database beside it (``attempt_ledger.sqlite``).
    A path that already looks like a database is used as-is.
    """
    if path.suffix.lower() in _SQLITE_SUFFIXES:
        return path
    return path.with_suffix(".sqlite")


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class AttemptLedger:
    """SQLite-backed ledger of model attempts.

    ``path`` defaults to ``<user data dir>/attempt_ledger.jsonl``
    (:func:`ultron.core.paths.get_data_dir`, honoring ``OPENJARVIS_HOME``);
    the database is created next to it as ``attempt_ledger.sqlite``.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = (
            Path(path) if path is not None else get_data_dir() / LEDGER_FILE_NAME
        )
        self._db_path = _database_path(self._path)
        self._lock = threading.RLock()
        self._ready = False

    @property
    def path(self) -> Path:
        """The configured (historical JSONL) location."""
        return self._path

    @property
    def database_path(self) -> Path:
        """Where the SQLite database actually lives."""
        return self._db_path

    # -- connection / schema ---------------------------------------------

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path), timeout=BUSY_TIMEOUT_SECONDS)
        try:
            # Per-connection pragmas: busy_timeout makes concurrent writers
            # wait instead of failing, synchronous=FULL keeps a committed
            # append durable across a crash. WAL is persistent in the file
            # and set once when the schema is created.
            conn.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_SECONDS * 1000)}")
            conn.execute("PRAGMA synchronous = FULL")
            yield conn
        finally:
            conn.close()

    def _ensure_schema(self, *, create: bool = False) -> bool:
        """Create the schema and import any legacy JSONL, once.

        Returns False when there is nothing to read and *create* is False
        (so plain reads never create an empty database).
        """
        with self._lock:
            if self._ready:
                return True
            if not create and not self._db_path.exists() and not self._path.exists():
                return False
            try:
                self._db_path.parent.mkdir(parents=True, exist_ok=True)
                # Two processes may initialise the same fresh database at
                # once; the journal-mode switch can report "locked" without
                # consulting busy_timeout, so retry it ourselves.
                deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
                while True:
                    try:
                        with self._connection() as conn:
                            conn.execute("PRAGMA journal_mode = WAL")
                            conn.executescript(_SCHEMA)
                        break
                    except sqlite3.OperationalError as exc:
                        if (
                            "locked" not in str(exc).lower()
                            or time.monotonic() >= deadline
                        ):
                            raise
                        time.sleep(0.05)
                if self._db_path != self._path:
                    self._migrate_jsonl()
            except (sqlite3.Error, OSError) as exc:
                logger.debug("Attempt ledger unavailable: %s", exc)
                return False
            self._ready = True
            return True

    def _migrate_jsonl(self) -> None:
        """Import the legacy JSONL file once, then rename it to ``.migrated``.

        ``BEGIN IMMEDIATE`` serializes concurrent first opens across
        processes: the loser waits on busy_timeout, then sees the flag and
        imports nothing. The rename happens after the commit; if another
        process wins the rename race the resulting OSError is ignored.
        """
        source = self._path
        if not source.exists():
            return
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                done = conn.execute(
                    "SELECT 1 FROM ledger_meta WHERE key = ?", (_MIGRATION_FLAG,)
                ).fetchone()
                if done is None:
                    for entry in self._read_jsonl(source):
                        self._insert(conn, entry)
                    conn.execute(
                        "INSERT OR REPLACE INTO ledger_meta (key, value)"
                        " VALUES (?, '1')",
                        (_MIGRATION_FLAG,),
                    )
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        try:
            os.replace(source, source.with_name(source.name + MIGRATED_SUFFIX))
        except OSError:
            # Left in place on purpose: the meta flag makes it read-only.
            pass

    @staticmethod
    def _read_jsonl(source: Path) -> Iterator[dict[str, Any]]:
        """Yield dict entries from *source*, skipping blank/corrupt lines."""
        with source.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(entry, dict):
                    yield entry

    @staticmethod
    def _insert(conn: sqlite3.Connection, entry: dict[str, Any]) -> None:
        payload = json.dumps(entry, sort_keys=True, separators=(",", ":"), default=str)
        conn.execute(
            "INSERT INTO attempts"
            " (run_id, task_type, created_at, outcome, total_tokens,"
            "  wall_time_seconds, payload)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                _as_text(entry.get("run_id")),
                _as_text(entry.get("task_type")),
                _as_float(entry.get("created_at")),
                _as_text(entry.get("outcome")),
                _as_int(entry.get("total_tokens")),
                _as_float(entry.get("wall_time_seconds")),
                payload,
            ),
        )

    # -- writing ---------------------------------------------------------

    def append(self, record: AttemptRecord) -> None:
        """Persist one attempt. Never raises — failures are logged and swallowed."""
        entry = _sanitize(record)
        with self._lock:
            if not self._ensure_schema(create=True):
                return
            try:
                with self._connection() as conn, conn:
                    self._insert(conn, entry)
            except (sqlite3.Error, OSError) as exc:
                logger.debug("Attempt ledger append failed: %s", exc)

    # -- reading ---------------------------------------------------------

    def attempts(
        self,
        *,
        run_id: str | None = None,
        task_type: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return stored attempts (oldest first), optionally filtered."""
        if not self._ensure_schema():
            return []
        clauses: list[str] = []
        params: list[Any] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if task_type is not None:
            clauses.append("task_type = ?")
            params.append(task_type)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = _SELECT_ATTEMPTS.format(where=where, limit="")
        if limit is not None:
            limit = int(limit)
            if limit <= 0:
                return []
            sql = _SELECT_ATTEMPTS.format(where=where, limit=" LIMIT ?")
            params.append(limit)
        try:
            with self._connection() as conn:
                rows = conn.execute(sql, params).fetchall()
        except (sqlite3.Error, OSError) as exc:
            logger.debug("Attempt ledger read failed: %s", exc)
            return []
        entries: list[dict[str, Any]] = []
        for (payload,) in reversed(rows):  # newest-first query -> oldest first
            try:
                entry = json.loads(payload)
            except (json.JSONDecodeError, ValueError, TypeError):
                continue
            if isinstance(entry, dict):
                entries.append(entry)
        return entries

    def runs(self) -> list[dict[str, Any]]:
        """Summarise every stored run: id, task type, attempts, tokens, outcome."""
        if not self._ensure_schema():
            return []
        try:
            with self._connection() as conn:
                rows = conn.execute(_SELECT_RUNS).fetchall()
        except (sqlite3.Error, OSError) as exc:
            logger.debug("Attempt ledger aggregate failed: %s", exc)
            return []
        return [
            {
                "run_id": row[0],
                "task_type": row[1] or "",
                "attempts": int(row[2]),
                "total_tokens": int(row[3]),
                "wall_time_seconds": float(row[4]),
                "ok": int(row[5]),
                "failed": int(row[6]),
                "first_at": row[7],
                "last_at": row[8],
            }
            for row in rows
        ]


__all__ = [
    "AttemptLedger",
    "AttemptRecord",
    "LEDGER_FILE_NAME",
    "MAX_MODELS_PER_TYPE",
    "VALID_ERROR_CLASSES",
    "VALID_OUTCOMES",
]
