"""Bodies of the API; the same names as in frontend/src/api/types.ts."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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
    team_id: str  # the team whose library holds the match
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


class PlayerSeason(BaseModel):
    """The values of FR-12, summed over the matches in which the player was on the pitch."""

    player_id: str
    name: str
    team_name: str
    matches: int
    minutes: int | None  # null when one of the matches has no minutes
    passes: int
    passing_accuracy: float | None
    progressive_passes: int
    shots: int
    shots_on_target: int
    goals: int
    xg: float | None  # null when one of the shots has no xG


class SeasonSummaryOut(BaseModel):
    season_id: str
    label: str
    matches: int
    players: list[PlayerSeason]


ReportType = Literal["post_match", "scouting"]


class ReportRequest(BaseModel):
    team_id: str
    type: ReportType
    match_id: str | None = None  # for a post-match report
    opponent_name: str | None = None  # for a scouting report

    @model_validator(mode="after")
    def names_its_subject(self) -> "ReportRequest":
        needed = self.match_id if self.type == "post_match" else self.opponent_name
        if not needed:
            raise ValueError("match_id or opponent_name is missing")
        return self


class ShareRequest(BaseModel):
    shared_with_players: bool


class OpponentOut(BaseModel):
    name: str
    matches: int


class MetricRow(BaseModel):
    """One value per column of the report; null when it is not available."""

    id: str
    name: str
    unit: str
    values: list[float | int | None]


class ReportShot(BaseModel):
    column: int
    x: float
    y: float
    outcome: str
    xg: float | None


class ReportSections(BaseModel):
    summary: list[str]
    # The teams of the match, or only the opponent.
    columns: list[str]
    key_metrics: list[MetricRow]
    shots_and_xg: list[str]
    shots: list[ReportShot]
    tactical_observations: list[str]


class ReportSummary(BaseModel):
    report_id: str
    team_id: str
    type: ReportType
    title: str
    author: str | None
    created_at: datetime
    shared_with_players: bool


class ReportOut(ReportSummary):
    match_ids: list[str]
    sections: ReportSections


class AdminMembershipOut(BaseModel):
    membership_id: str
    team_id: str
    team_name: str
    role: Role


class AdminUserOut(BaseModel):
    user_id: str
    name: str
    email: str
    is_admin: bool
    is_active: bool
    memberships: list[AdminMembershipOut]


class ChangeUserRequest(BaseModel):
    is_admin: bool | None = None
    is_active: bool | None = None


class RoleRequest(BaseModel):
    role: Role


class QuotaRequest(BaseModel):
    # Strict: true and "5" are not amounts of money.
    monthly_quota_usd: float = Field(strict=True, allow_inf_nan=False)


class CoachOut(BaseModel):
    name: str
    email: str


class TeamUsageOut(BaseModel):
    team_id: str
    name: str
    coaches: list[CoachOut]
    members: int
    matches: int
    storage_bytes: int
    requests: int
    tokens: int
    cost_usd: float
    monthly_quota_usd: float


class PlatformUsageOut(BaseModel):
    active_users: int
    monthly_budget_usd: float
    teams: list[TeamUsageOut]


class OfferOut(BaseModel):
    source_match_id: str
    competition: str
    season: str | None
    match_date: date | None
    home_team: str
    away_team: str
    home_score: int | None
    away_score: int | None
    # Set when the team has the match already (UC-04 A1).
    match_id: str | None


class CatalogueOut(BaseModel):
    attribution: str
    total: int
    matches: list[OfferOut]


class ImportRequest(BaseModel):
    team_id: str
    season_id: str
    source: Literal["statsbomb", "metrica", "idsse"]
    source_match_id: str
    match_date: date | None = None  # only used when the source has none


class ImportJobOut(BaseModel):
    job_id: str
    team_id: str
    season_id: str
    source: str
    title: str
    status: Literal["queued", "running", "succeeded", "failed"]
    attempts: int
    max_attempts: int
    error_message: str | None
    match_id: str | None
    requested_by: str | None
    created_at: datetime
    updated_at: datetime
    can_retry: bool


class ScoutingPlayer(BaseModel):
    """One player in one season; the values are described in docs/scouting-api.md."""

    profile_id: str
    origin: Literal["library", "open_data"]
    name: str
    team: str
    competition: str | None
    season: str
    gender: Literal["female", "male"] | None
    position: str | None
    matches: int
    minutes: int | None
    totals: Metrics
    profile: Metrics | None  # null when the player has too few minutes


class SimilarPlayer(ScoutingPlayer):
    score: float


class ScoutingPlayersOut(BaseModel):
    attribution: str
    total: int
    players: list[ScoutingPlayer]


class SimilarOut(BaseModel):
    attribution: str
    player: ScoutingPlayer
    similar: list[SimilarPlayer]
