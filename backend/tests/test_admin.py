from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from app.models import AiUsage, Membership, Team, User
from tests.conftest import PASSWORD, error

ADMIN, COACH = "user-deniz", "user-murat"


@pytest.fixture
def admin(demo, api):
    return api.sign_in("deniz.yildiz@example.com")


def users(admin):
    return {u["user_id"]: u for u in admin.get("/admin/users").json()}


def usage(admin, month="2026-12"):
    return admin.get(f"/admin/usage?month={month}").json()


def test_everybody_else_is_refused(demo, client):
    requests = [
        ("get", "/admin/users", None),
        ("get", "/admin/usage?month=2026-12", None),
        ("patch", f"/admin/users/{COACH}", {"is_admin": True}),
        ("patch", "/admin/memberships/any", {"role": "coach"}),
        ("put", "/admin/teams/team-itu/quota", {"monthly_quota_usd": 50}),
    ]
    for method, path, body in requests:
        more = {"json": body} if body else {}
        for user in (demo.coach, demo.analyst, demo.player, demo.stranger):
            error(getattr(user, method)(path, **more), 403, "forbidden")
        error(getattr(client, method)(f"/api{path}", **more), 401, "invalid_token")


def test_list_of_users(admin):
    found = users(admin)
    assert len(found) == 5
    murat = found[COACH]
    assert murat["memberships"][0].pop("membership_id")
    assert murat == {
        "user_id": COACH,
        "name": "Murat Kaya",
        "email": "murat.kaya@itu.edu.tr",
        "is_admin": False,
        "is_active": True,
        "memberships": [{"team_id": "team-itu", "team_name": "ITU Football", "role": "coach"}],
    }
    assert found[ADMIN]["is_admin"] is True


def test_deactivation_applies_at_once_and_ends_old_sessions(admin, demo, api):
    path = f"/admin/users/{COACH}"
    assert admin.patch(path, json={"is_active": False}).status_code == 204
    error(demo.coach.get("/auth/me"), 401, "invalid_token")
    error(api.log_in("murat.kaya@itu.edu.tr"), 403, "account_deactivated")
    assert users(admin)[COACH]["is_active"] is False

    assert admin.patch(path, json={"is_active": True}).status_code == 204
    error(demo.coach.get("/auth/me"), 401, "invalid_token")
    assert api.sign_in("murat.kaya@itu.edu.tr", PASSWORD).get("/auth/me").status_code == 200


def test_the_administrator_role_can_be_handed_over(admin, demo):
    own, other = f"/admin/users/{ADMIN}", f"/admin/users/{COACH}"
    error(admin.patch(own, json={"is_active": False}), 409, "own_account")
    error(admin.patch(own, json={"is_admin": False}), 409, "last_administrator")
    assert admin.patch(other, json={"is_admin": True}).status_code == 204
    assert demo.coach.get("/admin/users").status_code == 200
    assert admin.patch(own, json={"is_admin": False}).status_code == 204
    error(admin.get("/admin/users"), 403, "forbidden")
    error(demo.coach.patch(other, json={"is_admin": False}), 409, "last_administrator")


def test_a_deactivated_administrator_does_not_count(admin, db):
    db.execute(update(User).where(User.user_id == COACH).values(is_admin=True, is_active=False))
    db.commit()
    path = f"/admin/users/{ADMIN}"
    error(admin.patch(path, json={"is_admin": False}), 409, "last_administrator")


def test_changing_the_role_in_a_team(admin, demo, db):
    def member(user_id):
        return db.query(Membership).filter_by(user_id=user_id).one().membership_id

    analyst, player, coach = member("user-selin"), member("user-can"), member(COACH)
    error(admin.patch(f"/admin/memberships/{coach}", json={"role": "player"}), 409, "last_coach")
    assert admin.patch(f"/admin/memberships/{analyst}", json={"role": "coach"}).status_code == 204
    assert admin.patch(f"/admin/memberships/{coach}", json={"role": "player"}).status_code == 204
    error(demo.coach.get("/matches/match-kadikoy/shots"), 403, "forbidden")

    assert admin.patch(f"/admin/memberships/{player}", json={"role": "analyst"}).status_code == 204
    assert demo.player.get("/auth/me").json()["memberships"][0]["linked_player_id"] is None
    wrong = admin.patch(f"/admin/memberships/{player}", json={"role": "admin"})
    error(wrong, 422, "invalid_input", "role")


def test_unknown_ids(admin):
    error(admin.patch("/admin/users/x", json={"is_admin": True}), 404, "user_not_found")
    error(admin.patch("/admin/memberships/x", json={"role": "coach"}), 404, "membership_not_found")
    quota = admin.put("/admin/teams/x/quota", json={"monthly_quota_usd": 1})
    error(quota, 404, "team_not_found")


@pytest.mark.parametrize(("amount", "micro"), [(0, 0), (15, 15_000_000), (12.34, 12_340_000)])
def test_quota(admin, db, amount, micro):
    assert usage(admin)["teams"][0]["monthly_quota_usd"] == 5  # the default
    body = {"monthly_quota_usd": amount}
    assert admin.put("/admin/teams/team-itu/quota", json=body).status_code == 204
    assert usage(admin)["teams"][0]["monthly_quota_usd"] == amount
    assert db.get(Team, "team-itu").monthly_ai_quota_micro_usd == micro


@pytest.mark.parametrize("amount", ["-1", "1e9", '"5"', "true", "null", "NaN", "Infinity"])
def test_an_invalid_quota_keeps_the_old_one(admin, client, amount):
    admin.put("/admin/teams/team-itu/quota", json={"monthly_quota_usd": 7})
    response = client.put(
        "/api/admin/teams/team-itu/quota",
        headers={"Authorization": f"Bearer {admin.token}", "Content-Type": "application/json"},
        content=f'{{"monthly_quota_usd": {amount}}}',
    )
    assert response.status_code == 422
    assert response.json()["field"] == "monthly_quota_usd"
    assert usage(admin)["teams"][0]["monthly_quota_usd"] == 7


def call(day, request_id="r-1", team_id="team-itu", **changes):
    values = {
        "attempt_no": 1,
        "user_id": COACH,
        "purpose": "assistant",
        "model": "primary",
        "input_tokens": 1000,
        "output_tokens": 200,
        "cost_micro_usd": 1_250_000,
        "cost_estimated": False,
        "latency_ms": 900,
        "status": "ok",
    }
    values |= {"request_id": request_id, "team_id": team_id, "created_at": day, **changes}
    return AiUsage(**values)


def test_ai_use_of_a_month(admin, db):
    last, first = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)
    db.add_all(
        [
            call(first),
            # A retry of the same request, for which the provider sent no token counts
            call(first, input_tokens=None, output_tokens=None, cost_micro_usd=3),
            call(last, "r-2"),
            call(datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC), "r-3"),
            call(datetime(2027, 1, 1, tzinfo=UTC), "r-4"),
            call(first, "r-5", "evaluation"),
        ]
    )
    db.commit()

    def used(month):
        team = usage(admin, month)["teams"][0]
        return team["requests"], team["tokens"], team["cost_usd"]

    assert used("2026-12") == (2, 2400, 2.500003)
    assert used("2026-11") == (1, 1200, 1.25)
    assert used("2027-01") == (1, 1200, 1.25)
    assert used("2025-01") == (0, 0, 0)


def test_overview_of_the_teams(admin, demo):
    demo.stranger.post("/teams", json={"name": "a new team", "season_label": "2026/27"})
    before = usage(admin)
    assert (before["active_users"], before["monthly_budget_usd"]) == (5, 100)
    new, itu = before["teams"]
    assert (new["name"], new["matches"], new["storage_bytes"], new["members"]) == (
        "a new team",
        0,
        0,
        1,
    )
    assert itu["coaches"] == [{"name": "Murat Kaya", "email": "murat.kaya@itu.edu.tr"}]
    assert (itu["members"], itu["matches"]) == (3, 3)
    assert itu["storage_bytes"] > 0

    demo.coach.delete("/matches/match-kadikoy")
    admin.patch(f"/admin/users/{COACH}", json={"is_active": False})
    after = usage(admin)
    assert after["active_users"] == 4
    assert after["teams"][1]["matches"] == 2
    assert after["teams"][1]["storage_bytes"] < itu["storage_bytes"]


@pytest.mark.parametrize("month", ["", "2026-13", "2026-1", "december"])
def test_invalid_month(admin, month):
    error(admin.get(f"/admin/usage?month={month}"), 422, "invalid_input", "month")
