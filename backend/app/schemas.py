"""Bodies of the API; the same names as in frontend/src/api/types.ts."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.models import Membership, User

Role = Literal["coach", "analyst", "player"]
Side = Literal["home", "away"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
SeasonLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]


class RegisterRequest(BaseModel):
    name: Name
    email: str
    password: str
    invitation_token: str | None = None


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105


class CreateTeamRequest(BaseModel):
    name: Name
    season_label: SeasonLabel


class SeasonRequest(BaseModel):
    label: SeasonLabel


class InviteRequest(BaseModel):
    email: str
    role: Role


class ChangeMemberRequest(BaseModel):
    """Only the fields that are sent are changed; linked_player_id null removes the link."""

    role: Role | None = None
    linked_player_id: str | None = None


class SeasonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    season_id: str
    label: str


class MembershipOut(BaseModel):
    membership_id: str
    team_id: str
    team_name: str
    role: Role
    linked_player_id: str | None
    seasons: list[SeasonOut]

    @classmethod
    def of(cls, m: Membership) -> "MembershipOut":
        return cls(
            membership_id=m.membership_id,
            team_id=m.team_id,
            team_name=m.team.name,
            role=m.role,
            linked_player_id=m.linked_player_id,
            seasons=m.team.seasons,
        )


class UserOut(BaseModel):
    user_id: str
    name: str
    email: str
    is_admin: bool
    memberships: list[MembershipOut]

    @classmethod
    def of(cls, u: User) -> "UserOut":
        return cls(
            user_id=u.user_id,
            name=u.name,
            email=u.email,
            is_admin=u.is_admin,
            memberships=[MembershipOut.of(m) for m in u.memberships],
        )


class InvitationOut(BaseModel):
    email: str
    team_name: str
    role: Role


class MemberOut(BaseModel):
    membership_id: str
    user_id: str
    name: str
    email: str
    role: Role
    linked_player_id: str | None


class TeamInvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    invitation_id: str
    email: str
    role: Role
    status: Literal["pending", "expired"]
    expires_at: datetime


class TeamMembersOut(BaseModel):
    members: list[MemberOut]
    # Empty for everybody but the coach.
    invitations: list[TeamInvitationOut]


class MatchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    match_id: str
    match_date: date
    home_team: str
    away_team: str
    home_score: int
    away_score: int
    source: str
    has_tracking: bool


class MatchPlayer(BaseModel):
    player_id: str
    name: str
    side: Side
    position: str
    shirt_number: int | None


class MatchDetail(MatchSummary):
    season_label: str
    periods: list[int]
    players: list[MatchPlayer]


class ShotOut(BaseModel):
    event_id: str
    side: Side
    player_id: str
    player_name: str
    period: int
    minute: int
    x: float
    y: float
    body_part: str
    situation: str
    outcome: str
    xg: float | None


class HeatmapOut(BaseModel):
    events: int
    counts: list[list[int]]


class PassNode(BaseModel):
    player_id: str
    x: float
    y: float
    passes: int


class PassLink(BaseModel):
    player_a: str
    player_b: str
    passes: int


class PassNetworkOut(BaseModel):
    first_substitution: int | None
    nodes: list[PassNode]
    links: list[PassLink]


Metrics = dict[str, float | int | None]


class MatchMetricsOut(BaseModel):
    teams: dict[Side, Metrics]
    players: dict[str, Metrics]
