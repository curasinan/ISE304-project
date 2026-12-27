"""PostgreSQL usage store: the same rules as with SQLite, on the tables of the backend (GW-15).

These tests need a real PostgreSQL and are skipped without one:

    docker run --rm -e POSTGRES_PASSWORD=x -p 127.0.0.1:15499:5432 postgres:18.7-alpine
    TEST_POSTGRES_URL=postgresql://postgres:x@127.0.0.1:15499/postgres uv run pytest tests/usage

Every test makes a schema of its own and removes it. Nothing else in the database is touched.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from tacticlens_ai.gateway import build_gateway
from tacticlens_ai.settings import Settings
from tacticlens_ai.usage import PostgresUsageStore, QuotaDecision, UsageRecord

SERVER = os.environ.get("TEST_POSTGRES_URL", "")
needs_postgres = pytest.mark.skipif(not SERVER, reason="TEST_POSTGRES_URL is not set")

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
MONTH = "2026-12"
# The columns of docs/contracts.md, section 2, as the first migration of the backend makes them.
TABLES = """
CREATE TABLE teams (
    team_id VARCHAR(64) PRIMARY KEY,
    monthly_ai_quota_micro_usd BIGINT
);
CREATE TABLE ai_usage (
    attempt_id VARCHAR(64) PRIMARY KEY,
    request_id VARCHAR(64) NOT NULL,
    attempt_no INTEGER NOT NULL,
    team_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    purpose VARCHAR(20) NOT NULL,
    model VARCHAR(200) NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_micro_usd BIGINT NOT NULL,
    cost_estimated BOOLEAN NOT NULL,
    latency_ms INTEGER NOT NULL,
    status VARCHAR(20) NOT NULL,
    error_kind VARCHAR(30),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
INSERT INTO teams VALUES ('t-01', NULL), ('t-02', NULL);
"""


def record(**changes: object) -> UsageRecord:
    values: dict[str, object] = {
        "attempt_id": str(uuid.uuid4()),
        "request_id": "request-1",
        "attempt_no": 1,
        "team_id": "t-01",
        "user_id": "u-01",
        "purpose": "assistant",
        "model": "anthropic/claude-sonnet-5-6",
        "input_tokens": 100,
        "output_tokens": 50,
        "cost_micro_usd": 700,
        "cost_estimated": False,
        "latency_ms": 840,
        "status": "ok",
        "error_kind": None,
        "created_at": NOW,
    }
    values.update(changes)
    return UsageRecord(**values)


async def reserve(store: PostgresUsageStore, amount: int = 700, **changes: object) -> QuotaDecision:
    values: dict[str, object] = {
        "team_id": "t-01",
        "month": MONTH,
        "amount_micro_usd": amount,
        "default_limit_micro_usd": 2000,
        "system_limit_micro_usd": 1_000_000,
        "now": NOW,
        "ttl_seconds": 600,
    }
    values.update(changes)
    return await store.reserve(**values)


@pytest.fixture
async def url() -> AsyncIterator[str]:
    """The address of an empty schema with the two tables."""
    schema = f"test_{uuid.uuid4().hex}"
    async with await psycopg.AsyncConnection.connect(SERVER, autocommit=True) as db:
        await db.execute(f"CREATE SCHEMA {schema}")
        await db.execute(f"SET search_path TO {schema}")
        await db.execute(TABLES)
        # A server does not have to run in UTC, and the months of the store are in UTC anyway.
        yield f"{SERVER}?options=-csearch_path%3D{schema}%20-cTimeZone%3DEurope/Istanbul"
        await db.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def store(url: str) -> PostgresUsageStore:
    return PostgresUsageStore(url)


async def run(url: str, sql: str) -> list[tuple]:
    async with await psycopg.AsyncConnection.connect(url) as db:
        cursor = await db.execute(sql)
        return await cursor.fetchall() if cursor.description else []


@needs_postgres
async def test_gw15_postgres_keeps_every_field_of_an_attempt(
    store: PostgresUsageStore, url: str
) -> None:
    whole = record()
    without_tokens = record(
        input_tokens=None,
        output_tokens=None,
        cost_estimated=True,
        status="timeout",
        error_kind="timeout",
        created_at=NOW + timedelta(seconds=1),
    )

    await store.record(whole)
    await store.record(without_tokens)

    names = list(UsageRecord.model_fields)
    rows = await run(url, f"SELECT {', '.join(names)} FROM ai_usage ORDER BY created_at")  # noqa: S608
    stored = [UsageRecord(**dict(zip(names, row, strict=True))) for row in rows]
    assert stored == [whole, without_tokens]


@needs_postgres
async def test_gw15_postgres_counts_the_spend_per_team_and_calendar_month_in_utc(
    store: PostgresUsageStore,
) -> None:
    first = datetime(2026, 12, 1, tzinfo=UTC)
    after = datetime(2027, 1, 1, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    for moment, cost in [(first - tick, 1), (first, 20), (after - tick, 300), (after, 4000)]:
        await store.record(record(created_at=moment, cost_micro_usd=cost))
    await store.record(record(team_id="t-02", cost_micro_usd=50_000))

    assert await store.month_spend("t-01", "2026-11") == 1
    assert await store.month_spend("t-01", "2026-12") == 320
    assert await store.month_spend("t-01", "2027-01") == 4000
    assert await store.total_month_spend("2026-12") == 50_320
    assert await store.month_spend("t-03", "2026-12") == 0


@needs_postgres
async def test_gw15_postgres_reads_the_quota_that_the_administrator_has_set(
    store: PostgresUsageStore, url: str
) -> None:
    # A team without a quota, and a team that the backend does not know, get the default.
    assert await store.get_quota("t-01") is None
    assert await store.get_quota("evaluation") is None
    assert (await reserve(store, 2000, team_id="evaluation")).granted

    await run(url, "UPDATE teams SET monthly_ai_quota_micro_usd = 500 WHERE team_id = 't-01'")

    # It counts from the next request on (UC-14 step 5).
    assert await store.get_quota("t-01") == 500
    assert await reserve(store, 501) == QuotaDecision(False, None, "team", 500, 500)
    assert (await reserve(store, 500)).granted

    await run(url, "UPDATE teams SET monthly_ai_quota_micro_usd = 0 WHERE team_id = 't-01'")
    assert not (await reserve(store, 1)).granted


@needs_postgres
async def test_gw15_postgres_holds_an_amount_until_it_is_released_or_too_old(
    store: PostgresUsageStore,
) -> None:
    await store.record(record(cost_micro_usd=600))

    held = await reserve(store, 1000)
    assert held.granted
    assert held.remaining_micro_usd == 1400
    assert await store.reserved("t-01", MONTH, now=NOW) == 1000
    assert await reserve(store, 401) == QuotaDecision(False, None, "team", 2000, 400)

    await store.release(held.reservation_id)
    await store.release(held.reservation_id)  # already released: nothing happens
    assert await store.reserved("t-01", MONTH, now=NOW) == 0

    assert (await reserve(store, 1400, ttl_seconds=60)).granted
    assert not (await reserve(store, 1, now=NOW + timedelta(seconds=59))).granted
    assert (await reserve(store, 1400, now=NOW + timedelta(seconds=60))).granted


@needs_postgres
async def test_gw15_postgres_an_amount_held_in_one_month_does_not_count_in_the_next(
    store: PostgresUsageStore,
) -> None:
    assert (await reserve(store, 2000)).granted
    assert (await reserve(store, 2000, month="2027-01")).granted


@needs_postgres
async def test_gw16_postgres_checks_the_limit_of_all_teams_as_well(
    store: PostgresUsageStore,
) -> None:
    await store.record(record(team_id="t-02", cost_micro_usd=900))
    assert (await reserve(store, 500, team_id="t-02")).granted

    refused = await reserve(store, 700, system_limit_micro_usd=2000)

    assert refused == QuotaDecision(False, None, "system", 2000, 600)
    assert (await reserve(store, 600, system_limit_micro_usd=2000)).granted


@needs_postgres
async def test_gw15_postgres_requests_at_the_same_time_cannot_hold_more_than_the_limit(
    store: PostgresUsageStore,
) -> None:
    decisions = await asyncio.gather(*(reserve(store, 300) for _ in range(20)))

    assert sum(d.granted for d in decisions) == 6  # 6 x 300 of 2000
    assert await store.reserved("t-01", MONTH, now=NOW) == 1800


@needs_postgres
async def test_gw15_postgres_a_request_that_ends_during_the_check_is_counted(
    store: PostgresUsageStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Its cost is stored and its hold given back after the spend has been read: one of the
    # two has to count, or the next request gets an amount that is spent already.
    held = await reserve(store, 1500)
    read = store._limit_and_spend

    async def read_then_end(*args: Any, **named: Any) -> tuple[int | None, int, int]:
        values = await read(*args, **named)
        await store.record(record(cost_micro_usd=1500))
        await store.release(held.reservation_id)
        return values

    monkeypatch.setattr(store, "_limit_and_spend", read_then_end)

    assert not (await reserve(store, 1500)).granted


@needs_postgres
async def test_gw15_postgres_an_amount_of_zero_is_always_granted_and_a_negative_one_never(
    store: PostgresUsageStore,
) -> None:
    await store.record(record(cost_micro_usd=5000))

    assert await reserve(store, 0) == QuotaDecision(True, None, None, 2000, 0)
    with pytest.raises(ValueError, match="cannot be negative"):
        await reserve(store, -1)


@needs_postgres
async def test_ob02_postgres_the_check_and_a_reservation_leave_no_row(
    store: PostgresUsageStore, url: str
) -> None:
    await store.check()
    assert (await reserve(store)).granted

    assert await run(url, "SELECT * FROM ai_usage") == []


@needs_postgres
@pytest.mark.parametrize(
    "change",
    [
        "DROP TABLE ai_usage",
        "ALTER TABLE ai_usage DROP COLUMN latency_ms",
        "ALTER TABLE teams DROP COLUMN monthly_ai_quota_micro_usd",
    ],
)
async def test_ob02_postgres_the_check_fails_when_the_tables_are_not_as_agreed(
    store: PostgresUsageStore, url: str, change: str
) -> None:
    # Also the state before the backend has made its tables.
    await run(url, change)

    with pytest.raises(psycopg.Error):
        await store.check()


# A trigger stands in for the full disk: the server says the same, and only for a real row.
FULL_DISK = """
CREATE FUNCTION no_room() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION 'could not extend file' USING ERRCODE = 'disk_full'; END $$;
CREATE TRIGGER no_room BEFORE INSERT ON ai_usage FOR EACH ROW EXECUTE FUNCTION no_room();
"""


@needs_postgres
@pytest.mark.parametrize(
    ("change", "option", "error"),
    [
        (
            "SELECT 1",
            "%20-cdefault_transaction_read_only%3Don",
            psycopg.errors.ReadOnlySqlTransaction,
        ),
        (FULL_DISK, "", psycopg.errors.DiskFull),
        (
            "ALTER TABLE ai_usage ADD COLUMN season VARCHAR(64) NOT NULL",
            "",
            psycopg.errors.NotNullViolation,
        ),
    ],
    ids=["read only", "full disk", "a column that this layer does not know"],
)
async def test_ob02_postgres_without_a_place_for_its_record_no_question_is_let_through(
    url: str, change: str, option: str, error: type[Exception]
) -> None:
    # A model that is paid and not recorded would use up no quota: a team could go on for ever.
    await run(url, change)
    store = PostgresUsageStore(url + option)

    assert await store.total_month_spend(MONTH) == 0  # it can still be read
    with pytest.raises(error):
        await store.check()
    with pytest.raises(error):
        await reserve(store)
    assert await store.reserved("t-01", MONTH, now=NOW) == 0


@needs_postgres
async def test_gw15_postgres_does_not_wait_forever_for_a_lock(
    store: PostgresUsageStore, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tacticlens_ai.usage.postgres._WAIT_MS", 200)
    async with await psycopg.AsyncConnection.connect(url) as other:
        await other.execute("LOCK TABLE ai_usage IN ACCESS EXCLUSIVE MODE")

        with pytest.raises(psycopg.errors.QueryCanceled):
            async with asyncio.timeout(5):
                await store.record(record())

    await store.record(record())  # and it works again


@needs_postgres
async def test_gw15_postgres_a_connection_that_goes_silent_does_not_stop_all_teams(
    store: PostgresUsageStore, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A server that is cut off cannot end the wait itself: here it has ten minutes for that.
    monkeypatch.setattr("tacticlens_ai.usage.postgres._WAIT_MS", 600_000)
    monkeypatch.setattr("tacticlens_ai.usage.postgres._STEP_SECONDS", 0.3)
    async with await psycopg.AsyncConnection.connect(url) as other:
        await other.execute("LOCK TABLE ai_usage IN ACCESS EXCLUSIVE MODE")

        async with asyncio.timeout(10):
            teams = [reserve(store, team_id=f"t-{n:02}") for n in range(1, 5)]
            ends = await asyncio.gather(*teams, return_exceptions=True)
            with pytest.raises(TimeoutError):
                await store.record(record())

    assert [type(end) for end in ends] == [TimeoutError] * 4
    assert (await reserve(store)).granted  # and it works again


async def test_gw15_postgres_is_asked_with_the_time_limits_of_the_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[dict[str, Any]] = []

    async def connect(**login: Any) -> None:
        asked.append(login)
        raise psycopg.OperationalError

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", connect)
    with pytest.raises(psycopg.OperationalError):
        await PostgresUsageStore("postgresql://user:secret@db:5432/tacticlens").check()

    (login,) = asked
    assert login["connect_timeout"] == 5
    assert login["options"].split() == ["-c", "statement_timeout=5000"]


async def test_gw15_postgres_a_database_that_is_away_is_an_error_and_not_an_empty_one() -> None:
    # Port 9 of this computer: nothing listens there.
    store = PostgresUsageStore("postgresql://user:secret@127.0.0.1:9/tacticlens")

    with pytest.raises(psycopg.OperationalError):
        await store.check()
    with pytest.raises(psycopg.OperationalError):
        await reserve(store)


def test_gw15_postgres_an_address_that_cannot_work_stops_the_start_and_is_not_repeated() -> None:
    with pytest.raises(ValueError, match="TACTICLENS_DATABASE_URL") as caught:
        PostgresUsageStore("postgresql://user:hunter2@db:5432/x?no_such_option=1")

    assert "hunter2" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_gw15_the_gateway_uses_postgres_when_its_address_is_set() -> None:
    settings = Settings(
        _env_file=None, TACTICLENS_DATABASE_URL="postgresql://user:hunter2@db:5432/tacticlens"
    )

    assert isinstance(build_gateway(settings)._store, PostgresUsageStore)
    assert "hunter2" not in repr(settings)
