"""``UsageStore`` on the PostgreSQL of the backend (docs/contracts.md, section 2).

The backend owns the tables. This store adds rows to ``ai_usage``, which the admin panel
reads, and reads the quota that an administrator has set in ``teams``. It creates nothing.

What requests in flight hold is kept in this process and not in a table of the backend. So
**one process** has to serve all questions, as it does (Dockerfile). A new start forgets the
holds, but the requests that held them have ended with the old process.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict

from tacticlens_ai.usage.base import QuotaDecision, UsageRecord

_CONNECT_SECONDS = 5
_WAIT_MS = 5000  # for one statement, the wait for a lock included
# The two limits above need a server that answers. This one ends a step when the connection has
# gone silent, and the wait for a step of another question.
_STEP_SECONDS = 10.0
_COLUMNS = tuple(UsageRecord.model_fields)
_NAMES = ", ".join(_COLUMNS)
_INSERT = f"INSERT INTO ai_usage ({_NAMES}) VALUES ({', '.join(f'%({c})s' for c in _COLUMNS)})"  # noqa: S608
_LIMIT_AND_SPEND = """
SELECT (SELECT monthly_ai_quota_micro_usd FROM teams WHERE team_id = %(team_id)s),
       COALESCE(SUM(cost_micro_usd) FILTER (WHERE team_id = %(team_id)s), 0),
       COALESCE(SUM(cost_micro_usd), 0)
FROM ai_usage
WHERE created_at >= %(start)s AND created_at < %(end)s
"""


@dataclass(frozen=True)
class _Hold:
    team_id: str
    month: str
    amount: int
    expires_at: float


def _bounds(month: str) -> tuple[datetime, datetime]:
    """The first moment of a month written as ``YYYY-MM``, and of the month after it (UTC)."""
    year, number = map(int, month.split("-"))
    return (
        datetime(year, number, 1, tzinfo=UTC),
        datetime(year + number // 12, number % 12 + 1, 1, tzinfo=UTC),
    )


async def _try_to_record(db: psycopg.AsyncConnection) -> None:
    """Write a row and take it back. Fails where the record of a model call would be lost: no
    such table or column, no permission, a database that only reads, a full disk."""
    trial = UsageRecord(
        attempt_id=str(uuid.uuid4()),
        request_id="trial",
        attempt_no=1,
        team_id="trial",
        user_id="trial",
        purpose="assistant",
        model="trial",
        input_tokens=None,
        output_tokens=None,
        cost_micro_usd=0,
        cost_estimated=False,
        latency_ms=0,
        status="ok",
        error_kind=None,
        created_at=datetime.now(UTC),
    )
    async with db.transaction(force_rollback=True):
        await db.execute(_INSERT, trial.model_dump())


class PostgresUsageStore:
    def __init__(self, url: str) -> None:
        try:
            self._login: dict[str, Any] = conninfo_to_dict(url)
        except psycopg.ProgrammingError:
            self._login = {}
        if not self._login:
            # Outside the handler: the error of the driver can repeat the address, and that
            # holds the password.
            raise ValueError("TACTICLENS_DATABASE_URL is not the address of a PostgreSQL database")
        self._holds: dict[str, _Hold] = {}
        self._deciding = asyncio.Lock()

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[psycopg.AsyncConnection]:
        """One connection for one transaction: a question needs a few, each takes milliseconds,
        and a new start of the database leaves no broken connection behind."""
        options = f"{self._login.get('options', '')} -c statement_timeout={_WAIT_MS}"
        login = {**self._login, "options": options, "connect_timeout": _CONNECT_SECONDS}
        async with asyncio.timeout(_STEP_SECONDS):
            async with await psycopg.AsyncConnection.connect(**login) as connection:
                yield connection

    async def check(self) -> None:
        async with self._transaction() as db:
            await _try_to_record(db)
            await db.execute("SELECT team_id, monthly_ai_quota_micro_usd FROM teams WHERE false")

    async def record(self, row: UsageRecord) -> None:
        async with self._transaction() as db:
            await db.execute(_INSERT, row.model_dump())

    async def _limit_and_spend(
        self, team_id: str, month: str, *, to_record: bool = False
    ) -> tuple[int | None, int, int]:
        """The quota of the team, its spend in the month, and the spend of all teams.

        With ``to_record`` it fails when the cost of a call could not be stored afterwards.
        """
        start, end = _bounds(month)
        async with self._transaction() as db:
            if to_record:
                await _try_to_record(db)
            cursor = await db.execute(
                _LIMIT_AND_SPEND, {"team_id": team_id, "start": start, "end": end}
            )
            ((limit, team, everybody),) = await cursor.fetchall()
        return limit, int(team), int(everybody)

    async def month_spend(self, team_id: str, month: str) -> int:
        return (await self._limit_and_spend(team_id, month))[1]

    async def total_month_spend(self, month: str) -> int:
        return (await self._limit_and_spend("", month))[2]

    async def get_quota(self, team_id: str) -> int | None:
        async with self._transaction() as db:
            cursor = await db.execute(
                "SELECT monthly_ai_quota_micro_usd FROM teams WHERE team_id = %s", (team_id,)
            )
            row = await cursor.fetchone()
        return None if row is None else row[0]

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
        async with asyncio.timeout(_STEP_SECONDS), self._deciding:
            self._holds = {i: h for i, h in self._holds.items() if h.expires_at > moment}
            # The holds first and the spend after them: a request that ends in between is
            # counted twice for this one decision. The other way round it would not count.
            holds = [h for h in self._holds.values() if h.month == month]
            # No model is paid whose cost would be lost: the quota would then have no end.
            own_limit, team_spend, total_spend = await self._limit_and_spend(
                team_id, month, to_record=amount_micro_usd > 0
            )
            limit = default_limit_micro_usd if own_limit is None else own_limit
            team_left = limit - team_spend - sum(h.amount for h in holds if h.team_id == team_id)
            if amount_micro_usd == 0:
                return QuotaDecision(True, None, None, limit, max(team_left, 0))
            if amount_micro_usd > team_left:
                return QuotaDecision(False, None, "team", limit, max(team_left, 0))
            system_left = system_limit_micro_usd - total_spend - sum(h.amount for h in holds)
            if amount_micro_usd > system_left:
                return QuotaDecision(
                    False, None, "system", system_limit_micro_usd, max(system_left, 0)
                )
            reservation_id = str(uuid.uuid4())
            self._holds[reservation_id] = _Hold(
                team_id, month, amount_micro_usd, moment + ttl_seconds
            )
            return QuotaDecision(True, reservation_id, None, limit, max(team_left, 0))

    async def release(self, reservation_id: str) -> None:
        self._holds.pop(reservation_id, None)

    async def reserved(self, team_id: str, month: str, *, now: datetime) -> int:
        return sum(
            h.amount
            for h in self._holds.values()
            if (h.team_id, h.month) == (team_id, month) and h.expires_at > now.timestamp()
        )
