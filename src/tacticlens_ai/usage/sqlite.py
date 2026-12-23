"""``UsageStore`` on SQLite, for development and tests.

Every method is one short transaction on a local file. The calls are made
directly on the event loop: they take well under a millisecond on a local disk,
and a call that cannot be interleaved with another one is what makes ``reserve``
atomic inside one process. ``BEGIN IMMEDIATE`` makes it atomic across several
processes that share the file. The PostgreSQL implementation will use an
asynchronous driver and a row lock instead.
"""

import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from tacticlens_ai.usage.base import QuotaDecision, UsageRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id TEXT NOT NULL UNIQUE,
    request_id TEXT NOT NULL,
    attempt_no INTEGER NOT NULL,
    team_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    cost_estimated INTEGER NOT NULL,
    latency_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    error_kind TEXT,
    created_at TEXT NOT NULL,
    month TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_team_month ON usage (team_id, month);
CREATE INDEX IF NOT EXISTS usage_month ON usage (month);
CREATE TABLE IF NOT EXISTS quota (
    team_id TEXT PRIMARY KEY,
    monthly_limit_micro_usd INTEGER NOT NULL CHECK (monthly_limit_micro_usd >= 0),
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reservation (
    reservation_id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL,
    month TEXT NOT NULL,
    amount_micro_usd INTEGER NOT NULL CHECK (amount_micro_usd > 0),
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS reservation_month ON reservation (month, team_id);
CREATE TABLE IF NOT EXISTS store_check (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    checked_at REAL NOT NULL
);
"""

_COLUMNS = (
    "attempt_id, request_id, attempt_no, team_id, user_id, purpose, model, input_tokens, "
    "output_tokens, cost_micro_usd, cost_estimated, latency_ms, status, error_kind, created_at"
)


_OPEN_TIMEOUT_SECONDS = 5.0
_WAIT_MS = 5000  # for the write lock of another process
_CHECK_WAIT_MS = 100
_LARGEST_INTEGER = 2**63 - 1  # what an SQLite INTEGER column can hold


class SqliteUsageStore:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # The connection is used from one event loop only; an HTTP test client may run
        # that loop in a thread other than the one that built the store.
        self._db = sqlite3.connect(
            str(path), isolation_level=None, check_same_thread=False, timeout=_WAIT_MS / 1000
        )
        self._switch_to_wal()
        self._db.execute("PRAGMA synchronous = NORMAL")
        # Every statement of the schema is "CREATE ... IF NOT EXISTS", so a second process
        # that opens the same file at the same time finds the tables or creates them.
        self._db.executescript(_SCHEMA)

    def _switch_to_wal(self) -> None:
        # Two processes that open a new file at the same moment both change its journal
        # mode. SQLite refuses the second one at once, without the usual wait: try again.
        deadline = time.monotonic() + _OPEN_TIMEOUT_SECONDS
        while True:
            try:
                self._db.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError as error:
                if "locked" not in str(error) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """One write transaction; takes the write lock at once, so no other writer interleaves."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self._db
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        else:
            self._db.execute("COMMIT")

    def _sum(self, sql: str, *parameters: object) -> int:
        (value,) = self._db.execute(sql, parameters).fetchone()
        return int(value or 0)

    async def check(self) -> None:
        # A real write: on a full disk everything can still be read. The event loop stands
        # still while SQLite waits for a lock, so the wait is short here.
        self._db.execute(f"PRAGMA busy_timeout = {_CHECK_WAIT_MS}")
        try:
            with self._transaction() as db:
                db.execute(
                    "INSERT INTO store_check (id, checked_at) VALUES (1, ?) "
                    "ON CONFLICT (id) DO UPDATE SET checked_at = excluded.checked_at",
                    (time.time(),),
                )
        finally:
            self._db.execute(f"PRAGMA busy_timeout = {_WAIT_MS}")

    async def record(self, row: UsageRecord) -> None:
        with self._transaction() as db:
            db.execute(
                f"INSERT INTO usage ({_COLUMNS}, month) VALUES ({', '.join('?' * 16)})",  # noqa: S608
                (
                    row.attempt_id,
                    row.request_id,
                    row.attempt_no,
                    row.team_id,
                    row.user_id,
                    row.purpose,
                    row.model,
                    row.input_tokens,
                    row.output_tokens,
                    row.cost_micro_usd,
                    int(row.cost_estimated),
                    row.latency_ms,
                    row.status,
                    row.error_kind,
                    row.created_at.isoformat(),
                    row.month,
                ),
            )

    async def list_records(
        self, *, team_id: str | None = None, month: str | None = None
    ) -> list[UsageRecord]:
        """Stored attempts in the order they were written (not part of ``UsageStore``)."""
        conditions, parameters = [], []
        if team_id is not None:
            conditions.append("team_id = ?")
            parameters.append(team_id)
        if month is not None:
            conditions.append("month = ?")
            parameters.append(month)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self._db.execute(
            f"SELECT {_COLUMNS} FROM usage {where} ORDER BY seq",  # noqa: S608
            parameters,
        ).fetchall()
        names = [name.strip() for name in _COLUMNS.split(",")]
        return [
            UsageRecord.model_validate(
                {
                    **dict(zip(names, row, strict=True)),
                    "cost_estimated": bool(row[names.index("cost_estimated")]),
                    "created_at": datetime.fromisoformat(row[names.index("created_at")]),
                }
            )
            for row in rows
        ]

    async def month_spend(self, team_id: str, month: str) -> int:
        return self._sum(
            "SELECT SUM(cost_micro_usd) FROM usage WHERE team_id = ? AND month = ?", team_id, month
        )

    async def total_month_spend(self, month: str) -> int:
        return self._sum("SELECT SUM(cost_micro_usd) FROM usage WHERE month = ?", month)

    async def get_quota(self, team_id: str) -> int | None:
        row = self._db.execute(
            "SELECT monthly_limit_micro_usd FROM quota WHERE team_id = ?", (team_id,)
        ).fetchone()
        return None if row is None else int(row[0])

    async def set_quota(self, team_id: str, limit_micro_usd: int, updated_by: str) -> None:
        # ``type(...) is int``: True, 2.7 and infinity all pass a plain comparison.
        if type(limit_micro_usd) is not int or not 0 <= limit_micro_usd <= _LARGEST_INTEGER:
            raise ValueError(
                "a quota is a whole number of micro-USD that is not negative; "
                "the previous quota stays in place"
            )
        with self._transaction() as db:
            db.execute(
                "INSERT INTO quota (team_id, monthly_limit_micro_usd, updated_at, updated_by) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (team_id) DO UPDATE SET "
                "monthly_limit_micro_usd = excluded.monthly_limit_micro_usd, "
                "updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                (team_id, limit_micro_usd, datetime.now(UTC).isoformat(), updated_by),
            )

    async def reserve(
        self,
        *,
        team_id: str,
        month: str,
        amount_micro_usd: int,
        default_limit_micro_usd: int,
        system_limit_micro_usd: int,
        now: datetime,
        ttl_seconds: int,
    ) -> QuotaDecision:
        if amount_micro_usd < 0:
            raise ValueError("a reserved amount cannot be negative")
        moment = now.timestamp()
        with self._transaction() as db:
            db.execute("DELETE FROM reservation WHERE expires_at <= ?", (moment,))
            own_limit = await self.get_quota(team_id)
            limit = default_limit_micro_usd if own_limit is None else own_limit
            team_left = (
                limit
                - await self.month_spend(team_id, month)
                - self._sum(
                    "SELECT SUM(amount_micro_usd) FROM reservation WHERE team_id = ? AND month = ?",
                    team_id,
                    month,
                )
            )
            if amount_micro_usd == 0:
                return QuotaDecision(True, None, None, limit, max(team_left, 0))
            if amount_micro_usd > team_left:
                return QuotaDecision(False, None, "team", limit, max(team_left, 0))
            system_left = (
                system_limit_micro_usd
                - await self.total_month_spend(month)
                - self._sum("SELECT SUM(amount_micro_usd) FROM reservation WHERE month = ?", month)
            )
            if amount_micro_usd > system_left:
                return QuotaDecision(
                    False, None, "system", system_limit_micro_usd, max(system_left, 0)
                )
            reservation_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO reservation (reservation_id, team_id, month, amount_micro_usd, "
                "expires_at) VALUES (?, ?, ?, ?, ?)",
                (reservation_id, team_id, month, amount_micro_usd, moment + ttl_seconds),
            )
            return QuotaDecision(True, reservation_id, None, limit, max(team_left, 0))

    async def release(self, reservation_id: str) -> None:
        with self._transaction() as db:
            db.execute("DELETE FROM reservation WHERE reservation_id = ?", (reservation_id,))

    async def reserved(self, team_id: str, month: str, *, now: datetime) -> int:
        return self._sum(
            "SELECT SUM(amount_micro_usd) FROM reservation "
            "WHERE team_id = ? AND month = ? AND expires_at > ?",
            team_id,
            month,
            now.timestamp(),
        )
