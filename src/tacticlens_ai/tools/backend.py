"""The metrics API of the backend behind the tools (docs/contracts.md, section 3).

Every tool call reads the match again, with the token of the user who asks: the backend decides
what this user may see, and nothing is kept here. A failure is raised and becomes HTTP 503; it
never looks like a match without data.
"""

import unicodedata
from typing import Any, Literal

import httpx
from pydantic import BaseModel, TypeAdapter

from tacticlens_ai.auth.backend import backend_client, bearer
from tacticlens_ai.auth.base import AuthContext
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools.fake import (
    _SHOTS,
    _TEAM_METRICS,
    NOT_AVAILABLE,
    FakeMetricsProvider,
    _fold,
    _Player,
    _Team,
)
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    CompareTeamsOutput,
    PlayerSummaryInput,
    PlayerSummaryOutput,
    ShotsInput,
    ShotsOutput,
    StatValue,
    TeamMetricsInput,
    TeamMetricsOutput,
    ToolInput,
    ToolOutput,
)

# Read by the model, so without any digit.
DID_NOT_PLAY = "The team of the user did not play in this match: no side is its own."
NO_EVENTS = "There is no event data for this match."


class _ListedMatch(BaseModel):
    match_id: str
    home_team: str
    away_team: str


# None: the backend cannot compute the value. A field that is missing is an error, or a metric
# with a new name would look like one without data.
class _TeamMetrics(BaseModel):
    passes: StatValue | None  # no statistic of a tool; see NO_EVENTS
    possession: StatValue | None
    passing_accuracy: StatValue | None
    ppda: StatValue | None
    field_tilt: StatValue | None
    shots: StatValue | None
    shots_on_target: StatValue | None
    goals: StatValue | None
    xg: StatValue | None


class _PlayerMetrics(BaseModel):
    minutes: StatValue | None
    passes: StatValue | None
    progressive_passes: StatValue | None
    shots: StatValue | None
    goals: StatValue | None
    xg: StatValue | None


class _Sides(BaseModel):
    home: _TeamMetrics
    away: _TeamMetrics


class _MatchMetrics(BaseModel):
    teams: _Sides
    players: dict[str, _PlayerMetrics]


class _LinedUp(BaseModel):
    player_id: str
    name: str
    side: Literal["home", "away"]


class _MatchDetail(BaseModel):
    players: list[_LinedUp]


class _Error(BaseModel):
    code: str


class _MatchDeleted(Exception):
    pass


_MATCHES = TypeAdapter(list[_ListedMatch])


def _shown(name: str) -> str:
    """A name as the output of a tool takes it: one line of at most 80 characters."""
    printable = "".join(" " if unicodedata.category(char) == "Cc" else char for char in name)
    return " ".join(printable.split())[:80] or "Unknown"


def _own_side(match: _ListedMatch, team_name: str) -> Literal["home", "away"] | None:
    # First as in the reports of the backend. "KADIKÖY" is "Kadıköy" too, if no name is equal.
    for fold in (str.casefold, _fold):
        if fold(match.home_team) == fold(team_name):
            return "home"
        if fold(match.away_team) == fold(team_name):
            return "away"
    return None


def _team(name: str, values: _TeamMetrics, players: list[_Player]) -> _Team:
    def unless_empty(names: dict[str, Any]) -> _TeamMetrics | None:
        return values if any(getattr(values, stat) is not None for stat in names) else None

    # Not validated again: a value may be None here, and the stand-in leaves it out.
    return _Team.model_construct(
        name=_shown(name),
        metrics=unless_empty(_TEAM_METRICS),
        shots=unless_empty(_SHOTS),
        players=tuple(players),
    )


class BackendMetricsProvider:
    """Reads one match over HTTP and hands it to the code of the stand-in.

    So the IDs, the names, the search for a player and the differences are the same as in the
    evaluation, which runs on the sample data.
    """

    def __init__(
        self, url: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        url = url or Settings().backend_url
        if url is None:
            raise ValueError("TACTICLENS_BACKEND_URL is not set.")
        self._client = backend_client(url, transport=transport)

    async def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool:
        return await self._find(match_id, team_id, ctx) is not None

    async def team_metrics(self, args: TeamMetricsInput, ctx: AuthContext) -> TeamMetricsOutput:
        return await self._run("team_metrics", args, ctx, TeamMetricsOutput)

    async def shots(self, args: ShotsInput, ctx: AuthContext) -> ShotsOutput:
        return await self._run("shots", args, ctx, ShotsOutput)

    async def player_summary(
        self, args: PlayerSummaryInput, ctx: AuthContext
    ) -> PlayerSummaryOutput:
        return await self._run("player_summary", args, ctx, PlayerSummaryOutput)

    async def compare_teams(self, args: CompareTeamsInput, ctx: AuthContext) -> CompareTeamsOutput:
        return await self._run("compare_teams", args, ctx, CompareTeamsOutput)

    async def _run[Output: ToolOutput](
        self, tool: str, args: ToolInput, ctx: AuthContext, output: type[Output]
    ) -> Output:
        found = await self._find(args.match_id, args.team_id, ctx)
        if found is None:
            return output(found=False, reason=NOT_AVAILABLE)
        match, team_name = found
        own_side = _own_side(match, team_name)
        if own_side is None and tool != "player_summary":
            return output(found=False, reason=DID_NOT_PLAY)

        path = f"/api/matches/{match.match_id}"
        line_up: list[_LinedUp] = []
        try:
            metrics = _MatchMetrics.model_validate_json(await self._get(f"{path}/metrics", ctx))
            if tool == "player_summary":
                line_up = _MatchDetail.model_validate_json(await self._get(path, ctx)).players
        except _MatchDeleted:  # after the list named it
            return output(found=False, reason=NOT_AVAILABLE)
        teams = metrics.teams
        # The backend counts nothing as 0, and the model would tell it as the result of a match.
        if not any(side.passes or side.shots for side in (teams.home, teams.away)):
            return output(found=False, reason=NO_EVENTS)

        players: dict[str, list[_Player]] = {"home": [], "away": []}
        for player in line_up:
            values = metrics.players[player.player_id].model_dump()
            players[player.side].append(_Player.model_construct(name=_shown(player.name), **values))
        home = _team(match.home_team, teams.home, players["home"])
        away = _team(match.away_team, teams.away, players["away"])
        own, opponent = (away, home) if own_side == "away" else (home, away)
        one_match = {"match_id": args.match_id, "team_id": args.team_id}
        stand_in = FakeMetricsProvider(
            {"matches": [{**one_match, "own": own, "opponent": opponent}]}
        )
        return await getattr(stand_in, tool)(args, ctx)

    async def _find(
        self, match_id: str, team_id: str, ctx: AuthContext
    ) -> tuple[_ListedMatch, str] | None:
        """The match and the name of the team, if the match is in a season of this team.

        The backend shows a user the matches of all of their teams and does not say whose a match
        is. Without this a member of two teams could ask about a match of one with the quota of
        the other.
        """
        for membership in ctx.memberships:
            if membership.team_id != team_id:
                continue
            if membership.team_name is None or membership.seasons is None:
                raise ValueError("The backend did not say the name or the seasons of the team.")
            for season in membership.seasons:
                answer = await self._get("/api/matches", ctx, season_id=season.season_id)
                for match in _MATCHES.validate_json(answer):
                    if match.match_id == match_id:
                        return match, membership.team_name
        return None

    async def _get(self, path: str, ctx: AuthContext, **params: str) -> bytes:
        if ctx.token is None:
            raise ValueError("The identity does not come from the backend: it has no token.")
        answer = await self._client.get(
            path, params=params, headers=bearer(ctx.token.get_secret_value())
        )
        # Any other 404 says that the address is wrong, and nothing about a match.
        if answer.status_code == 404 and _Error.model_validate_json(answer.content).code == (
            "match_not_found"
        ):
            raise _MatchDeleted
        answer.raise_for_status()  # a redirect is an error too
        return answer.content
