"""Gateway: monthly cost quota per team, the system-wide cap, concurrent requests.

Scenarios GW-08, GW-09 and GW-16.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from support.fake_llm import LOCAL, PRIMARY, Fail, Reply
from support.gateway_factory import NOW, ONE_REQUEST, ask, config_data, in_flight, make_gateway
from tacticlens_ai.gateway import Admission, AllModelsFailed, ProviderRejected, QuotaExceeded
from tacticlens_ai.gateway.errors import format_usd
from tacticlens_ai.usage import SqliteUsageStore

MONTH = "2026-12"


async def test_gw09_with_the_quota_just_above_one_request_the_next_request_is_refused() -> None:
    # The acceptance test of FR-37, word for word.
    h = make_gateway()
    await h.store.set_quota("t-01", ONE_REQUEST + 1, updated_by="admin-1")

    await h.gateway.complete(ask())
    with pytest.raises(QuotaExceeded) as caught:
        await h.gateway.complete(ask())

    assert len(h.client.calls) == 1  # the refused request called no model
    error = caught.value
    assert (error.team_id, error.scope) == ("t-01", "team")
    assert (error.limit_micro_usd, error.remaining_micro_usd) == (ONE_REQUEST + 1, 1)
    assert await h.store.month_spend("t-01", MONTH) == ONE_REQUEST


async def test_gw09_the_refusal_names_the_quota_what_is_left_and_who_can_change_it() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", ONE_REQUEST + 1, updated_by="admin-1")
    await h.gateway.complete(ask())

    with pytest.raises(QuotaExceeded) as caught:
        await h.gateway.complete(ask())

    message = str(caught.value)
    assert "monthly AI cost quota" in message
    assert "t-01" in message
    assert "0.000701" in message  # the quota, in US dollars
    assert "0.000001" in message  # what is left of it
    assert "administrator" in message


async def test_gw09_a_quota_that_exactly_covers_one_request_admits_it() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", ONE_REQUEST, updated_by="admin-1")

    await h.gateway.complete(ask())
    with pytest.raises(QuotaExceeded) as caught:
        await h.gateway.complete(ask())

    assert caught.value.remaining_micro_usd == 0


async def test_gw09_a_quota_below_one_request_refuses_the_first_request() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", ONE_REQUEST - 1, updated_by="admin-1")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    assert h.client.calls == []
    assert await h.store.list_records() == []


async def test_gw09_a_changed_quota_applies_from_the_next_request_on() -> None:
    # UC-14 step 5.
    h = make_gateway()
    await h.store.set_quota("t-01", 0, updated_by="admin-1")
    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    await h.store.set_quota("t-01", 5 * ONE_REQUEST, updated_by="admin-1")
    await h.gateway.complete(ask())

    await h.store.set_quota("t-01", ONE_REQUEST, updated_by="admin-1")
    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())
    assert len(h.client.calls) == 1


async def test_gw09_a_team_without_a_quota_row_gets_the_default_and_never_no_limit() -> None:
    data = config_data()
    data["quota"]["default_team_monthly_usd"] = "0.0007"
    h = make_gateway(config=data)

    await h.gateway.complete(ask(team_id="t-new"))
    with pytest.raises(QuotaExceeded) as caught:
        await h.gateway.complete(ask(team_id="t-new"))

    assert caught.value.limit_micro_usd == 700


async def test_gw09_the_quota_of_one_team_does_not_touch_another_team() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 0, updated_by="admin-1")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask(team_id="t-01"))
    result = await h.gateway.complete(ask(team_id="t-02"))

    assert result.text == "answer"


async def test_gw09_a_new_calendar_month_starts_with_the_whole_quota() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", ONE_REQUEST, updated_by="admin-1")
    h.clock.now = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)
    await h.gateway.complete(ask())
    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    h.clock.now = datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC)
    await h.gateway.complete(ask())

    assert await h.store.month_spend("t-01", "2026-12") == ONE_REQUEST
    assert await h.store.month_spend("t-01", "2027-01") == ONE_REQUEST


async def test_gw09_the_cheap_model_is_admitted_at_its_own_lower_price() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 100, updated_by="admin-1")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask(model="primary"))  # estimate: 700
    await h.gateway.complete(ask(model="cheap"))  # estimate: 35

    assert await h.store.month_spend("t-01", MONTH) == 35


async def test_gw09_the_local_model_needs_no_quota() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 0, updated_by="admin-1")

    result = await h.gateway.complete(ask(model="local"))

    assert result.cost_micro_usd == 0


async def test_gw09_one_admission_covers_all_model_calls_of_one_question() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 1000, updated_by="admin-1")

    async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
        assert await in_flight(h) == ONE_REQUEST
        # A second question at the same time does not fit into what is left.
        with pytest.raises(QuotaExceeded):
            async with h.gateway.admission(team_id="t-01", purpose="assistant"):
                pass
        # The admitted question is not checked again between its own model calls, and
        # it keeps its share of the quota until the whole question has ended.
        await h.gateway.complete(ask(), admission=admission)
        assert await in_flight(h) == ONE_REQUEST
        await h.gateway.complete(ask(), admission=admission)
        assert await in_flight(h) == ONE_REQUEST

    assert len(h.client.calls) == 2
    assert await in_flight(h) == 0


async def test_gw09_an_admission_cannot_be_used_for_another_team() -> None:
    h = make_gateway()

    async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
        with pytest.raises(ValueError, match="t-02"):
            await h.gateway.complete(ask(team_id="t-02"), admission=admission)

    assert h.client.calls == []


@pytest.mark.parametrize(
    ("script", "error"),
    [
        ({PRIMARY: Fail("bad_request")}, ProviderRejected),
        ({PRIMARY: Fail("server_error")}, AllModelsFailed),
    ],
)
async def test_gw09_a_failed_request_gives_its_reserved_amount_back(
    script: dict, error: type[Exception]
) -> None:
    h = make_gateway(script)

    with pytest.raises(error):
        await h.gateway.complete(ask(purpose="evaluation"))

    assert await in_flight(h) == 0


async def test_gw08_twenty_concurrent_requests_are_all_answered_and_recorded() -> None:
    h = make_gateway({PRIMARY: Reply(delay=0.01)})

    results = await asyncio.gather(
        *(h.gateway.complete(ask(user_id=f"u-{i:02d}")) for i in range(20))
    )

    assert [r.text for r in results] == ["answer"] * 20
    assert len({r.request_id for r in results}) == 20
    rows = await h.store.list_records()
    assert len(rows) == 20
    assert {row.user_id for row in rows} == {f"u-{i:02d}" for i in range(20)}
    assert {row.status for row in rows} == {"ok"}
    assert await h.store.month_spend("t-01", MONTH) == 20 * ONE_REQUEST
    assert await in_flight(h) == 0


async def test_gw08_concurrent_requests_cannot_spend_more_than_the_quota() -> None:
    h = make_gateway({PRIMARY: Reply(delay=0.01)})
    quota = 5 * ONE_REQUEST + 300
    await h.store.set_quota("t-01", quota, updated_by="admin-1")

    results = await asyncio.gather(
        *(h.gateway.complete(ask()) for _ in range(20)), return_exceptions=True
    )

    answered = [r for r in results if not isinstance(r, BaseException)]
    refused = [r for r in results if isinstance(r, QuotaExceeded)]
    assert (len(answered), len(refused)) == (5, 15)
    assert len(h.client.calls) == 5
    assert await h.store.month_spend("t-01", MONTH) == 5 * ONE_REQUEST <= quota


async def test_gw08_two_gateways_on_one_store_file_share_one_quota(tmp_path: Path) -> None:
    path = tmp_path / "usage.sqlite3"
    first = make_gateway({PRIMARY: Reply(delay=0.01)}, store=SqliteUsageStore(path))
    second = make_gateway({PRIMARY: Reply(delay=0.01)}, store=SqliteUsageStore(path))
    await first.store.set_quota("t-01", 5 * ONE_REQUEST, updated_by="admin-1")

    results = await asyncio.gather(
        *(h.gateway.complete(ask()) for h in [first, second] * 10), return_exceptions=True
    )

    assert len([r for r in results if not isinstance(r, BaseException)]) == 5
    assert len([r for r in results if isinstance(r, QuotaExceeded)]) == 15
    assert await second.store.month_spend("t-01", MONTH) == 5 * ONE_REQUEST
    first.store.close()
    second.store.close()


async def test_gw16_the_system_wide_cap_refuses_a_team_that_still_has_quota() -> None:
    data = config_data()
    data["quota"]["system_monthly_usd"] = "0.0015"  # room for two requests, not for three
    h = make_gateway(config=data)

    await h.gateway.complete(ask(team_id="t-01"))
    await h.gateway.complete(ask(team_id="t-02"))
    with pytest.raises(QuotaExceeded) as caught:
        await h.gateway.complete(ask(team_id="t-03"))

    error = caught.value
    assert error.scope == "system"
    assert (error.limit_micro_usd, error.remaining_micro_usd) == (1500, 100)
    assert "whole system" in str(error)
    assert "administrator" in str(error)
    assert len(h.client.calls) == 2


async def test_gw16_requests_in_flight_of_all_teams_count_towards_the_cap() -> None:
    data = config_data()
    data["quota"]["system_monthly_usd"] = "0.0015"
    h = make_gateway({PRIMARY: Reply(delay=0.01)}, config=data)

    results = await asyncio.gather(
        *(h.gateway.complete(ask(team_id=f"t-{i:02d}")) for i in range(6)), return_exceptions=True
    )

    assert len([r for r in results if not isinstance(r, BaseException)]) == 2
    assert len(h.client.calls) == 2


async def test_gw09_an_admission_cannot_be_used_for_another_purpose() -> None:
    h = make_gateway()

    async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
        with pytest.raises(ValueError, match="report"):
            await h.gateway.complete(ask(purpose="report"), admission=admission)

    assert h.client.calls == []


async def test_gw09_a_quota_lowered_below_the_spend_reports_that_nothing_is_left() -> None:
    h = make_gateway()
    await h.gateway.complete(ask())
    await h.store.set_quota("t-01", 500, updated_by="admin-1")

    with pytest.raises(QuotaExceeded) as caught:
        await h.gateway.complete(ask())

    assert (caught.value.limit_micro_usd, caught.value.remaining_micro_usd) == (500, 0)
    assert "0.00 of 0.0005 US dollars" in str(caught.value)


def test_gw09_amounts_in_messages_have_two_to_six_decimal_places() -> None:
    assert [format_usd(n) for n in (0, 1, 701, 500_000, 5_000_000, 1_500_000, 123_456_789)] == [
        "0.00",
        "0.000001",
        "0.000701",
        "0.50",
        "5.00",
        "1.50",
        "123.456789",
    ]


@pytest.mark.parametrize(("model", "quota"), [("local", 0), ("cheap", 40)])
async def test_gw09_an_admission_for_a_cheaper_model_does_not_cover_a_dearer_one(
    model: str, quota: int
) -> None:
    # The free local model is always admitted and holds nothing; the cheap model holds
    # 35 micro-USD. Neither may pay for a call to the primary model.
    h = make_gateway()
    await h.store.set_quota("t-01", quota, updated_by="admin-1")

    async with h.gateway.admission(team_id="t-01", purpose="assistant", model=model) as admission:
        with pytest.raises(ValueError, match="primary"):
            await h.gateway.complete(ask(model="primary"), admission=admission)

    assert h.client.calls == []
    assert await h.store.month_spend("t-01", "2026-12") == 0


async def test_gw09_an_admission_for_a_dearer_model_covers_a_restart_on_a_cheaper_one() -> None:
    h = make_gateway({PRIMARY: Fail("timeout")})

    async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
        with pytest.raises(AllModelsFailed):
            await h.gateway.complete(ask(allow_fallback=False), admission=admission)
        result = await h.gateway.complete(
            ask(model="local", allow_fallback=False), admission=admission
        )

    assert result.provider_model == LOCAL


async def test_gw09_an_admission_cannot_be_used_after_it_was_released() -> None:
    h = make_gateway()
    async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
        await h.gateway.complete(ask(), admission=admission)

    with pytest.raises(ValueError, match="not open"):
        await h.gateway.complete(ask(), admission=admission)

    assert len(h.client.calls) == 1


async def test_gw09_only_an_admission_that_the_gateway_issued_is_accepted() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 0, updated_by="admin-1")
    made_by_hand = Admission(
        team_id="t-01", purpose="assistant", request_id="r-1", reservation_id=None
    )

    with pytest.raises(ValueError, match="not open"):
        await h.gateway.complete(ask(), admission=made_by_hand)

    assert h.client.calls == []


async def test_gw09_a_held_amount_counts_for_the_configured_time_and_no_longer() -> None:
    h = make_gateway()  # reservation_ttl_seconds = 600
    await h.store.set_quota("t-01", ONE_REQUEST, updated_by="admin-1")
    await h.gateway.admit(team_id="t-01", purpose="assistant")  # never released: its process died

    h.clock.now = NOW + timedelta(seconds=599)
    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    h.clock.now = NOW + timedelta(seconds=600)
    result = await h.gateway.complete(ask())

    assert result.text == "answer"


async def test_gw08_each_purpose_is_checked_against_its_own_estimate() -> None:
    config = config_data()
    config["quota"]["request_estimate_tokens"]["report"] = {"input": 10, "output": 5}
    h = make_gateway(config=config)
    await h.store.set_quota("t-01", 100, updated_by="admin-1")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask(purpose="assistant"))  # expected to cost 700
    result = await h.gateway.complete(ask(purpose="report"))  # expected to cost 10 x 2 + 5 x 10

    assert result.text == "answer"


@pytest.mark.parametrize("scope", ["team", "system"])
def test_a_small_rest_does_not_contradict_the_message(scope: str) -> None:
    error = QuotaExceeded(
        team_id="t-01",
        scope=scope,
        month="2026-12",
        limit_micro_usd=10_000,
        remaining_micro_usd=10_000,
    )
    # The first version said "is used up: 0.01 of 0.01 US dollars are left".
    assert (
        "is used up: the rest for 2026-12 (UTC), 0.01 of 0.01 US dollars, does not cover "
        "another request. An administrator can change"
    ) in str(error)
