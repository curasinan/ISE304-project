"""Usage records and quotas: the interface the gateway needs from a database.

The gateway reaches usage data only through ``UsageStore``. ``SqliteUsageStore``
implements it for development; the team's PostgreSQL will implement the same
interface (docs/contracts.md, section 2).

Money is an integer number of micro-USD (1 US dollar = 1,000,000), so that a
quota comparison gives the same result on every database.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

Purpose = Literal["assistant", "report", "evaluation"]
PURPOSES: tuple[Purpose, ...] = ("assistant", "report", "evaluation")

AttemptStatus = Literal["ok", "timeout", "interrupted", "provider_error", "rejected"]
QuotaScope = Literal["team", "system"]


def month_of(moment: datetime) -> str:
    """The calendar month of a moment, in UTC, written as ``YYYY-MM``."""
    return moment.astimezone(UTC).strftime("%Y-%m")


class UsageRecord(BaseModel):
    """One attempt to call a model. A request with retries or a fallback has several."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: str
    request_id: str
    attempt_no: int = Field(ge=1)
    team_id: str
    user_id: str
    purpose: Purpose
    model: str
    input_tokens: int | None = Field(ge=0)
    output_tokens: int | None = Field(ge=0)
    cost_micro_usd: int = Field(ge=0)
    cost_estimated: bool
    latency_ms: int = Field(ge=0)
    status: AttemptStatus
    error_kind: str | None = None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _in_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at needs a time zone; a time without one is ambiguous")
        return value.astimezone(UTC)

    @property
    def month(self) -> str:
        return month_of(self.created_at)


@dataclass(frozen=True)
class QuotaDecision:
    """The answer to "may this team hold this amount of its monthly quota?".

    ``remaining_micro_usd`` is what was left before this request: the limit less
    the recorded spend and less the amounts held by requests in flight.
    """

    granted: bool
    reservation_id: str | None
    scope: QuotaScope | None  # which limit refused; None when granted
    limit_micro_usd: int
    remaining_micro_usd: int


class UsageStore(Protocol):
    async def check(self) -> None:
        """Raise unless the store can be written now: every request has to hold an amount.

        It is asked every few seconds, so it is quick, also when the answer is no. It
        changes nothing that another method returns.
        """

    async def record(self, row: UsageRecord) -> None:
        """Store one attempt."""

    async def month_spend(self, team_id: str, month: str) -> int:
        """Recorded cost of one team in one calendar month (UTC), in micro-USD."""

    async def total_month_spend(self, month: str) -> int:
        """Recorded cost of all teams in one calendar month (UTC), in micro-USD."""

    async def get_quota(self, team_id: str) -> int | None:
        """The monthly limit of a team, or None when the team has no quota row."""

    async def set_quota(self, team_id: str, limit_micro_usd: int, updated_by: str) -> None:
        """Set the monthly limit. Raises ValueError for a negative limit and keeps the old one."""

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
        """Check the limits and hold ``amount_micro_usd`` in one atomic step.

        The amount is granted when the team's limit (its quota row, else the
        default) and the system-wide limit both still cover it after the recorded
        spend of the month and the amounts held by other requests. A held amount
        stops counting when it is released or ``ttl_seconds`` after it was granted.
        """

    async def release(self, reservation_id: str) -> None:
        """Give a held amount back. Unknown or already released IDs are ignored."""

    async def reserved(self, team_id: str, month: str, *, now: datetime) -> int:
        """Micro-USD that requests of this team hold at this moment."""
