import pytest
from sqlalchemy import update

from app.models import Invitation, now
from tests.conftest import error

COACH, OTHER = "coach@example.com", "other@example.com"


@pytest.fixture
def coach(api):
    return api.new_user(COACH)


@pytest.fixture
def team(coach):
    response = coach.post("/teams", json={"name": "ITU Football", "season_label": "2026/27"})
    assert response.status_code == 201
    return response.json()


def invite(user, team, email=OTHER, role="player"):
    body = {"email": email, "role": role}
    return user.post(f"/teams/{team['team_id']}/invitations", json=body)


def members(user, team):
    return user.get(f"/teams/{team['team_id']}/members")


def test_the_creator_becomes_the_coach(coach, team):
    assert team["role"] == "coach"
    assert team["linked_player_id"] is None
    assert [s["label"] for s in team["seasons"]] == ["2026/27"]
    assert coach.get("/auth/me").json()["memberships"] == [team]


def test_blank_team_name(coach):
    response = coach.post("/teams", json={"name": " ", "season_label": "2026/27"})
    error(response, 422, "invalid_input", "name")


def test_a_season_is_added_once(coach, team):
    path = f"/teams/{team['team_id']}/seasons"
    assert coach.post(path, json={"label": "2027/28"}).status_code == 201
    error(coach.post(path, json={"label": "2027/28"}), 409, "season_exists", "label")


def test_a_new_person_registers_through_the_invitation(api, client, coach, team, mails):
    assert invite(coach, team, " Other@Example.com ", "analyst").json()["status"] == "pending"
    mail = mails[0]
    assert (mail.to, mail.link) == (OTHER, f"https://web.test/invitations/{mail.token}")
    assert client.get(f"/api/invitations/{mail.token}").json() == {
        "email": OTHER,
        "team_name": "ITU Football",
        "role": "analyst",
    }
    assert api.register(OTHER, invitation_token=mail.token).status_code == 201
    joined = api.sign_in(OTHER).get("/auth/me").json()["memberships"]
    assert [(m["team_id"], m["role"]) for m in joined] == [(team["team_id"], "analyst")]
    error(client.get(f"/api/invitations/{mail.token}"), 410, "invitation_expired")


def test_a_refused_invitation_creates_no_account(api, coach, team, mails):
    error(api.register(OTHER, invitation_token="unknown"), 410, "invitation_expired")
    invite(coach, team)
    response = api.register("third@example.com", invitation_token=mails[0].token)
    error(response, 403, "wrong_account")
    error(api.log_in(OTHER), 401, "invalid_credentials")
    error(api.log_in("third@example.com"), 401, "invalid_credentials")


def test_an_existing_user_accepts_once(api, coach, team, mails):
    other, third = api.new_user(OTHER), api.new_user("third@example.com")
    invite(coach, team)
    path = f"/invitations/{mails[0].token}/accept"
    error(third.post(path), 403, "wrong_account")
    assert other.post(path).status_code == 204
    error(other.post(path), 410, "invitation_expired")
    error(invite(coach, team), 409, "already_member", "email")


def test_expired_cancelled_and_replaced_invitations(client, coach, team, db, mails):
    first = invite(coach, team).json()
    db.execute(update(Invitation).values(expires_at=now()))
    db.commit()
    error(client.get(f"/api/invitations/{mails[0].token}"), 410, "invitation_expired")
    assert [i["status"] for i in members(coach, team).json()["invitations"]] == ["expired"]

    second = invite(coach, team).json()
    assert [i["invitation_id"] for i in members(coach, team).json()["invitations"]] == [
        second["invitation_id"]
    ]
    path = f"/teams/{team['team_id']}/invitations"
    error(coach.delete(f"{path}/{first['invitation_id']}"), 404, "invitation_not_found")
    assert coach.delete(f"{path}/{second['invitation_id']}").status_code == 204
    error(client.get(f"/api/invitations/{mails[1].token}"), 410, "invitation_expired")


@pytest.mark.parametrize("role", ["analyst", "player"])
def test_only_the_coach_manages_the_team(api, coach, team, mails, role):
    invite(coach, team, role=role)
    api.register(OTHER, invitation_token=mails[0].token)
    other = api.sign_in(OTHER)
    path = f"/teams/{team['team_id']}"
    own = next(m for m in members(coach, team).json()["members"] if m["email"] == OTHER)
    member = f"{path}/members/{own['membership_id']}"
    invite(coach, team, "third@example.com")
    assert len(members(other, team).json()["members"]) == 2
    assert members(other, team).json()["invitations"] == []
    for refused in (
        invite(other, team, "fourth@example.com"),
        other.post(f"{path}/seasons", json={"label": "2030/31"}),
        other.patch(member, json={"role": "coach"}),
        other.delete(member),
        other.delete(f"{path}/invitations/any"),
    ):
        error(refused, 403, "forbidden")


def test_a_team_is_invisible_to_others(api, coach, team):
    other = api.new_user(OTHER)
    path = f"/teams/{team['team_id']}"
    member = f"{path}/members/{team['membership_id']}"
    for refused in (
        members(other, team),
        invite(other, team),
        other.patch(member, json={"role": "player"}),
        other.delete(member),
    ):
        error(refused, 404, "team_not_found")
    # The coach of another team cannot reach this member through the own team either.
    own = other.post("/teams", json={"name": "Rivals", "season_label": "2026/27"}).json()
    through = f"/teams/{own['team_id']}/members/{team['membership_id']}"
    error(other.delete(through), 404, "member_not_found")


def test_the_last_coach_stays(api, coach, team, mails):
    own = f"/teams/{team['team_id']}/members/{team['membership_id']}"
    error(coach.patch(own, json={"role": "player"}), 409, "last_coach")
    error(coach.delete(own), 409, "last_coach")
    invite(coach, team, role="coach")
    api.register(OTHER, invitation_token=mails[0].token)
    assert coach.delete(own).status_code == 204
    error(members(coach, team), 404, "team_not_found")


def test_linking_a_player_account(demo):
    path = "/teams/team-itu/members"
    found = demo.coach.get(path).json()["members"]
    by_role = {m["role"]: f"{path}/{m['membership_id']}" for m in found}

    linked = demo.coach.patch(by_role["player"], json={"linked_player_id": "player-7"})
    assert linked.json()["linked_player_id"] == "player-7"
    # A field that is not sent stays as it is; null takes the link away.
    same = demo.coach.patch(by_role["player"], json={"role": "player"})
    assert same.json()["linked_player_id"] == "player-7"
    gone = demo.coach.patch(by_role["player"], json={"linked_player_id": None})
    assert gone.json()["linked_player_id"] is None

    wrong = demo.coach.patch(by_role["player"], json={"linked_player_id": "nobody"})
    error(wrong, 404, "player_not_found", "linked_player_id")
    staff = demo.coach.patch(by_role["analyst"], json={"linked_player_id": "player-7"})
    error(staff, 422, "not_a_player", "linked_player_id")
