"""SQLite usage store: usage rows, quotas and the atomic reservation (GW-15)."""

import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from tacticlens_ai.usage import SqliteUsageStore, UsageRecord, month_of

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
MONTH = "2026-12"
_counter = iter(range(1, 10_000))


def record(**changes: object) -> UsageRecord:
    n = next(_counter)
    values: dict[str, object] = {
        "attempt_id": f"00000000-0000-4000-8000-{n:012d}",
        "request_id": f"10000000-0000-4000-8000-{n:012d}",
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


async def reserve(store: SqliteUsageStore, amount: int = 700, **changes: object):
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


async def test_gw15_usage_rows_and_quotas_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "usage.sqlite3"
    first = SqliteUsageStore(path)
    row = record(input_tokens=None, output_tokens=None, cost_estimated=True, error_kind="timeout")
    await first.record(row)
    await first.set_quota("t-01", 5_000_000, updated_by="admin-1")
    first.close()

    second = SqliteUsageStore(path)

    assert await second.list_records() == [row]
    assert await second.get_quota("t-01") == 5_000_000
    assert await second.month_spend("t-01", MONTH) == 700
    second.close()


async def test_gw15_a_write_that_fails_does_not_stop_the_next_ones(tmp_path: Path) -> None:
    store = SqliteUsageStore(tmp_path / "usage.sqlite3")
    row = record()
    await store.record(row)

    with pytest.raises(sqlite3.IntegrityError):
        await store.record(row)  # the same attempt twice

    after = record()
    await store.record(after)
    assert await store.list_records() == [row, after]


async def test_gw15_the_store_creates_the_directory_of_its_file(tmp_path: Path) -> None:
    store = SqliteUsageStore(tmp_path / "data" / "nested" / "usage.sqlite3")

    await store.record(record())

    assert (tmp_path / "data" / "nested" / "usage.sqlite3").is_file()
    store.close()


async def test_gw15_spend_is_counted_per_team_and_per_calendar_month_in_utc() -> None:
    store = SqliteUsageStore(":memory:")
    istanbul = timezone(timedelta(hours=3))
    await store.record(record(cost_micro_usd=100))
    await store.record(record(cost_micro_usd=250, status="timeout", cost_estimated=True))
    await store.record(record(cost_micro_usd=40, team_id="t-02"))
    # 02:00 on 1 January in Istanbul is still 31 December in UTC.
    await store.record(
        record(cost_micro_usd=5, created_at=datetime(2027, 1, 1, 2, 0, tzinfo=istanbul))
    )
    await store.record(record(cost_micro_usd=7, created_at=datetime(2027, 1, 1, 0, 0, tzinfo=UTC)))

    assert await store.month_spend("t-01", "2026-12") == 355
    assert await store.month_spend("t-01", "2027-01") == 7
    assert await store.month_spend("t-02", "2026-12") == 40
    assert await store.month_spend("t-03", "2026-12") == 0
    assert await store.total_month_spend("2026-12") == 395


async def test_gw15_records_can_be_listed_per_team_and_month_in_the_order_they_were_written() -> (
    None
):
    store = SqliteUsageStore(":memory:")
    a, b, c = record(), record(team_id="t-02"), record(created_at=datetime(2027, 1, 3, tzinfo=UTC))
    for row in (a, b, c):
        await store.record(row)

    assert await store.list_records() == [a, b, c]
    assert await store.list_records(team_id="t-01") == [a, c]
    assert await store.list_records(team_id="t-01", month="2026-12") == [a]


async def test_gw15_a_time_without_a_time_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        record(created_at=datetime(2026, 12, 22, 12, 0))


async def test_gw15_a_reservation_is_granted_while_the_limit_covers_it_and_refused_after() -> None:
    store = SqliteUsageStore(":memory:")

    first = await reserve(store)
    second = await reserve(store)
    third = await reserve(store)

    assert (first.granted, second.granted, third.granted) == (True, True, False)
    assert first.reservation_id != second.reservation_id
    assert third.reservation_id is None
    assert (third.scope, third.limit_micro_usd, third.remaining_micro_usd) == ("team", 2000, 600)
    assert await store.reserved("t-01", MONTH, now=NOW) == 1400


async def test_gw15_recorded_spend_and_reservations_both_count_against_the_limit() -> None:
    store = SqliteUsageStore(":memory:")
    await store.record(record(cost_micro_usd=700))

    first = await reserve(store)
    second = await reserve(store)

    assert (first.granted, second.granted) == (True, False)
    assert second.remaining_micro_usd == 600


async def test_gw15_a_released_reservation_frees_its_amount() -> None:
    store = SqliteUsageStore(":memory:")
    first = await reserve(store, amount=2000)
    assert (await reserve(store)).granted is False

    await store.release(first.reservation_id)
    await store.release(first.reservation_id)  # releasing twice does no harm

    assert await store.reserved("t-01", MONTH, now=NOW) == 0
    assert (await reserve(store)).granted is True


async def test_gw15_a_reservation_that_was_never_released_stops_counting_after_its_time_limit() -> (
    None
):
    store = SqliteUsageStore(":memory:")
    await reserve(store, amount=2000, ttl_seconds=600)

    just_before = await reserve(store, now=NOW + timedelta(seconds=599))
    just_after = await reserve(store, now=NOW + timedelta(seconds=600))

    assert (just_before.granted, just_after.granted) == (False, True)
    assert await store.reserved("t-01", MONTH, now=NOW + timedelta(seconds=600)) == 700


async def test_gw15_the_quota_row_of_a_team_wins_over_the_default() -> None:
    store = SqliteUsageStore(":memory:")
    await store.set_quota("t-01", 700, updated_by="admin-1")

    first = await reserve(store)
    second = await reserve(store)

    assert (first.granted, second.granted) == (True, False)
    assert (second.limit_micro_usd, second.remaining_micro_usd) == (700, 0)
    assert await store.get_quota("t-02") is None


async def test_gw15_a_negative_quota_is_refused_and_the_old_one_stays() -> None:
    # UC-14 E1.
    store = SqliteUsageStore(":memory:")
    await store.set_quota("t-01", 900, updated_by="admin-1")

    with pytest.raises(ValueError, match="negative"):
        await store.set_quota("t-01", -1, updated_by="admin-2")

    assert await store.get_quota("t-01") == 900


async def test_gw15_a_quota_can_be_changed_and_a_quota_of_zero_blocks_the_team() -> None:
    store = SqliteUsageStore(":memory:")
    await store.set_quota("t-01", 900, updated_by="admin-1")
    await store.set_quota("t-01", 0, updated_by="admin-2")

    refused = await reserve(store, amount=1)

    assert await store.get_quota("t-01") == 0
    assert (refused.granted, refused.limit_micro_usd) == (False, 0)


async def test_gw15_the_system_limit_counts_the_spend_and_the_reservations_of_all_teams() -> None:
    store = SqliteUsageStore(":memory:")
    await store.record(record(team_id="t-01", cost_micro_usd=400))
    held = await reserve(store, team_id="t-02", amount=500, system_limit_micro_usd=1500)

    refused = await reserve(store, team_id="t-03", amount=700, system_limit_micro_usd=1500)
    granted = await reserve(store, team_id="t-03", amount=600, system_limit_micro_usd=1500)

    assert held.granted is True
    assert (refused.granted, refused.scope) == (False, "system")
    assert (refused.limit_micro_usd, refused.remaining_micro_usd) == (1500, 600)
    assert granted.granted is True


async def test_gw15_an_amount_of_zero_is_always_granted_and_holds_nothing() -> None:
    store = SqliteUsageStore(":memory:")
    await store.set_quota("t-01", 0, updated_by="admin-1")

    decision = await reserve(store, amount=0)

    assert decision.granted is True
    assert await store.reserved("t-01", MONTH, now=NOW) == 0


async def test_gw15_two_connections_to_one_file_see_each_others_reservations(
    tmp_path: Path,
) -> None:
    path = tmp_path / "usage.sqlite3"
    first, second = SqliteUsageStore(path), SqliteUsageStore(path)

    one = await reserve(first, amount=1500)
    two = await reserve(second, amount=1500)
    await first.release(one.reservation_id)
    three = await reserve(second, amount=1500)

    assert (one.granted, two.granted, three.granted) == (True, False, True)
    first.close()
    second.close()


ISTANBUL = timezone(timedelta(hours=3))


def test_gw15_a_record_keeps_its_time_in_utc() -> None:
    row = record(created_at=datetime(2027, 1, 1, 2, 30, tzinfo=ISTANBUL))

    assert row.created_at.utcoffset() == timedelta(0)
    assert row.created_at.isoformat() == "2026-12-31T23:30:00+00:00"
    assert row.month == "2026-12"


def test_gw15_the_month_of_a_moment_is_its_month_in_utc() -> None:
    assert month_of(datetime(2027, 1, 1, 2, 30, tzinfo=ISTANBUL)) == "2026-12"
    assert month_of(datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)) == "2026-12"
    assert month_of(datetime(2027, 1, 1, 0, 0, tzinfo=UTC)) == "2027-01"


async def test_gw15_the_held_amount_of_a_team_ends_exactly_at_its_time_limit() -> None:
    store = SqliteUsageStore(":memory:")
    await reserve(store, amount=700, ttl_seconds=600)

    assert await store.reserved("t-01", MONTH, now=NOW + timedelta(seconds=599)) == 700
    assert await store.reserved("t-01", MONTH, now=NOW + timedelta(seconds=600)) == 0
    assert await store.reserved("t-02", MONTH, now=NOW) == 0
    assert await store.reserved("t-01", "2027-01", now=NOW) == 0


async def test_gw15_records_of_one_team_keep_their_written_order_across_months() -> None:
    store = SqliteUsageStore(":memory:")
    january = record(created_at=datetime(2027, 1, 3, tzinfo=UTC))
    december = record()
    for row in (january, record(team_id="t-02"), december):
        await store.record(row)

    assert await store.list_records(team_id="t-01") == [january, december]


async def test_gw15_what_is_left_is_never_reported_as_less_than_nothing() -> None:
    store = SqliteUsageStore(":memory:")
    await store.record(record(cost_micro_usd=700))
    await store.set_quota("t-01", 500, updated_by="admin-1")

    team = await reserve(store, amount=1)
    system = await reserve(store, team_id="t-02", amount=1, system_limit_micro_usd=600)

    assert (team.granted, team.scope, team.remaining_micro_usd) == (False, "team", 0)
    assert (system.granted, system.scope, system.remaining_micro_usd) == (False, "system", 0)


async def test_gw15_a_negative_amount_cannot_be_reserved() -> None:
    store = SqliteUsageStore(":memory:")

    with pytest.raises(ValueError, match="negative"):
        await reserve(store, amount=-1)

    assert await store.reserved("t-01", MONTH, now=NOW) == 0


_WORKER = """
import asyncio, sys
from datetime import UTC, datetime
from tacticlens_ai.usage import SqliteUsageStore

async def main() -> None:
    store = SqliteUsageStore(sys.argv[1])
    granted = 0
    for _ in range(25):
        decision = await store.reserve(
            team_id="t-01", month="2026-12", amount_micro_usd=700,
            default_limit_micro_usd=10 * 700, system_limit_micro_usd=10**9,
            now=datetime(2026, 12, 22, 12, 0, tzinfo=UTC), ttl_seconds=600,
        )
        granted += decision.granted
    print(granted)

asyncio.run(main())
"""


def test_gw15_several_processes_on_one_file_cannot_reserve_more_than_the_limit(
    tmp_path: Path,
) -> None:
    path = tmp_path / "usage.sqlite3"
    SqliteUsageStore(path).close()  # create the tables once, before the race

    workers = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _WORKER, str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    outputs = [worker.communicate(timeout=60) for worker in workers]

    assert [error for _, error in outputs] == [""] * 4  # no "database is locked"
    assert sum(int(out) for out, _ in outputs) == 10  # 100 tries, room for exactly 10


@pytest.mark.parametrize("limit", [-1, True, 2.7, float("inf"), float("nan"), 2**63, "5", None])
async def test_gw15_a_quota_has_to_be_a_whole_amount_that_is_not_negative(limit: object) -> None:
    # The backend's admin action is likely to compute dollars times a million with floats.
    store = SqliteUsageStore(":memory:")
    await store.set_quota("t-01", 900, updated_by="admin-1")

    with pytest.raises(ValueError, match="quota"):
        await store.set_quota("t-01", limit, updated_by="admin-1")

    assert await store.get_quota("t-01") == 900


_OPENER = """
import sys, time
from tacticlens_ai.usage import SqliteUsageStore

time.sleep(max(0.0, float(sys.argv[2]) - time.time()))  # every worker opens at the same moment
SqliteUsageStore(sys.argv[1]).close()
"""


def test_gw15_several_processes_can_create_the_database_at_the_same_moment(
    tmp_path: Path,
) -> None:
    # Two workers of one service start together and both find no database yet.
    path = tmp_path / "new" / "usage.sqlite3"
    start_at = str(time.time() + 1.5)

    workers = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _OPENER, str(path), start_at],
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(6)
    ]
    errors = [worker.communicate(timeout=60)[1] for worker in workers]

    assert [error.strip().splitlines()[-1:] for error in errors] == [[]] * 6


async def test_gw15_an_amount_held_in_one_month_does_not_count_in_the_next() -> None:
    store = SqliteUsageStore(":memory:")

    december = await reserve(store, 700, default_limit_micro_usd=700)
    january = await reserve(store, 700, default_limit_micro_usd=700, month="2027-01")

    assert (december.granted, january.granted) == (True, True)


async def test_gw15_a_quota_change_records_who_made_it(tmp_path: Path) -> None:
    path = tmp_path / "usage.sqlite3"
    store = SqliteUsageStore(path)

    await store.set_quota("t-01", 5_000_000, updated_by="u-admin-7")

    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT updated_by FROM quota WHERE team_id = 't-01'").fetchone()
    assert row == ("u-admin-7",)


def test_gw15_a_usage_row_cannot_have_a_negative_cost() -> None:
    with pytest.raises(ValidationError):
        record(cost_micro_usd=-1)


# --- the check behind GET /health ---------------------------------------------------------


async def test_ob02_the_check_passes_and_leaves_the_records_alone(tmp_path: Path) -> None:
    store = SqliteUsageStore(tmp_path / "usage.sqlite3")
    await store.record(record())

    await store.check()
    await store.check()

    assert len(await store.list_records()) == 1
    assert await store.reserved("t-01", MONTH, now=NOW) == 0


async def test_ob02_the_check_fails_when_nothing_can_be_written(tmp_path: Path) -> None:
    # As on a full disk: reading works, and every question needs to hold an amount.
    store = SqliteUsageStore(tmp_path / "usage.sqlite3")
    store._db.execute("PRAGMA query_only = ON")

    assert await store.total_month_spend(MONTH) == 0
    with pytest.raises(sqlite3.OperationalError):
        await store.check()


async def test_ob02_the_check_does_not_wait_long_for_another_writer(tmp_path: Path) -> None:
    store = SqliteUsageStore(tmp_path / "usage.sqlite3")
    with closing(sqlite3.connect(tmp_path / "usage.sqlite3", isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            await store.check()
        # The service answers nothing else while SQLite waits.
        assert time.monotonic() - started < 1
        other.execute("ROLLBACK")

    await store.check()
    # A question still waits for its turn as long as before.
    assert store._db.execute("PRAGMA busy_timeout").fetchone() == (5000,)
