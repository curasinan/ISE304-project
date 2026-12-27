"""Stand-in for the backend's metrics: fixed sample data behind the real interface.

It implements ``MetricsProvider`` exactly as the backend will. The data are in
``fixtures/matches.json``; nothing is computed from events here. Switching to
the real provider is one configuration value (``TACTICLENS_METRICS_PROVIDER``).
"""

import json
import unicodedata
from decimal import Decimal
from importlib import resources
from typing import Any

from pydantic import BaseModel, ConfigDict

from tacticlens_ai.auth.base import AuthContext
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    CompareTeamsOutput,
    PlayerSummaryInput,
    PlayerSummaryOutput,
    ShotsInput,
    ShotsOutput,
    Side,
    Stat,
    StatValue,
    TeamMetricsInput,
    TeamMetricsOutput,
)

# Reasons are read by the model. They carry no number and repeat nothing a caller sent.
NOT_AVAILABLE = "The match is not available."
NO_TEAM_METRICS = "No team metrics for this match."
NO_SHOTS = "No shot data for this match."
NO_PLAYER = "No player with that name in this match."
SEVERAL_PLAYERS = "More than one player matches that name."

# id -> (display name, unit), in the order the statistics are returned.
_TEAM_METRICS = {
    "possession": ("Possession", "%"),
    "passing_accuracy": ("Passing accuracy", "%"),
    "ppda": ("PPDA", ""),
    "field_tilt": ("Field tilt", "%"),
}
_SHOTS = {
    "shots": ("Shots", ""),
    "shots_on_target": ("Shots on target", ""),
    "goals": ("Goals", ""),
    "xg": ("xG", ""),
}
_PLAYER = {
    "minutes": ("Minutes played", ""),
    "passes": ("Passes", ""),
    "progressive_passes": ("Progressive passes", ""),
    "shots": ("Shots", ""),
    "goals": ("Goals", ""),
    "xg": ("xG", ""),
}


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Player(_Record):
    name: str
    minutes: StatValue
    passes: StatValue
    progressive_passes: StatValue
    shots: StatValue
    goals: StatValue
    xg: StatValue | None  # None: not computed yet (UC-08 E1)


class _TeamMetrics(_Record):
    possession: StatValue
    passing_accuracy: StatValue
    ppda: StatValue
    field_tilt: StatValue


class _TeamShots(_Record):
    shots: StatValue
    shots_on_target: StatValue
    goals: StatValue
    xg: StatValue | None  # None: not computed yet (UC-08 E1)


class _Team(_Record):
    name: str
    metrics: _TeamMetrics | None
    shots: _TeamShots | None
    players: tuple[_Player, ...]


class _Match(_Record):
    match_id: str
    team_id: str  # the team whose library holds the match
    own: _Team
    opponent: _Team


def _sample_data() -> dict[str, Any]:
    text = (
        resources.files("tacticlens_ai.tools").joinpath("fixtures/matches.json").read_text("utf-8")
    )
    return json.loads(text)


def _fold(text: str) -> str:
    """A name as people type it: any case, extra spaces, Turkish letters without their marks."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(plain.casefold().replace("ı", "i").split())


def _difference(first: StatValue, second: StatValue) -> StatValue:
    """First minus second as an exact decimal: 54.3 - 45.7 is 8.6."""
    if isinstance(first, int) and isinstance(second, int):
        return first - second
    return float(Decimal(str(first)) - Decimal(str(second)))


class FakeMetricsProvider:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        matches = (data if data is not None else _sample_data())["matches"]
        self._matches = {match["match_id"]: _Match.model_validate(match) for match in matches}

    def _visible(self, match_id: str, team_id: str, ctx: AuthContext) -> _Match | None:
        """The match, if it is in the library of this team and the user belongs to the team."""
        match = self._matches.get(match_id)
        if match is None or match.team_id != team_id:
            return None
        if not any(membership.team_id == team_id for membership in ctx.memberships):
            return None
        return match

    async def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool:
        return self._visible(match_id, team_id, ctx) is not None

    async def team_metrics(self, args: TeamMetricsInput, ctx: AuthContext) -> TeamMetricsOutput:
        match = self._visible(args.match_id, args.team_id, ctx)
        if match is None:
            return TeamMetricsOutput(found=False, reason=NOT_AVAILABLE)
        team = _side(match, args.team)
        if team.metrics is None:
            return TeamMetricsOutput(found=False, reason=NO_TEAM_METRICS)
        return TeamMetricsOutput(found=True, stats=_stats(_TEAM_METRICS, team.metrics, match, team))

    async def shots(self, args: ShotsInput, ctx: AuthContext) -> ShotsOutput:
        match = self._visible(args.match_id, args.team_id, ctx)
        if match is None:
            return ShotsOutput(found=False, reason=NOT_AVAILABLE)
        team = _side(match, args.team)
        if team.shots is None:
            return ShotsOutput(found=False, reason=NO_SHOTS)
        return ShotsOutput(found=True, stats=_stats(_SHOTS, team.shots, match, team))

    async def player_summary(
        self, args: PlayerSummaryInput, ctx: AuthContext
    ) -> PlayerSummaryOutput:
        match = self._visible(args.match_id, args.team_id, ctx)
        if match is None:
            return PlayerSummaryOutput(found=False, reason=NOT_AVAILABLE)
        wanted = _fold(args.player)
        players = [
            (team, player) for team in (match.own, match.opponent) for player in team.players
        ]
        hits = [(team, player) for team, player in players if _fold(player.name) == wanted]
        if not hits:  # the first name or the surname alone
            hits = [
                (team, player) for team, player in players if wanted in _fold(player.name).split()
            ]
        if not hits:
            return PlayerSummaryOutput(found=False, reason=NO_PLAYER)
        if len(hits) > 1:
            return PlayerSummaryOutput(found=False, reason=SEVERAL_PLAYERS)
        team, player = hits[0]
        return PlayerSummaryOutput(
            found=True, stats=_stats(_PLAYER, player, match, team, player=player.name)
        )

    async def compare_teams(self, args: CompareTeamsInput, ctx: AuthContext) -> CompareTeamsOutput:
        match = self._visible(args.match_id, args.team_id, ctx)
        if match is None:
            return CompareTeamsOutput(found=False, reason=NOT_AVAILABLE)
        own, opponent = match.own, match.opponent
        stats: list[Stat] = []
        for names, first, second in (
            (_TEAM_METRICS, own.metrics, opponent.metrics),
            (_SHOTS, own.shots, opponent.shots),
        ):
            if first is None or second is None:
                continue
            for stat_id, (name, unit) in names.items():
                ours, theirs = getattr(first, stat_id), getattr(second, stat_id)
                if ours is None or theirs is None:
                    continue
                stats += [
                    _stat(stat_id, name, ours, unit, match, team=own.name),
                    _stat(stat_id, name, theirs, unit, match, team=opponent.name),
                    _stat(
                        f"{stat_id}_diff",
                        f"{name} difference ({own.name} minus {opponent.name})",
                        _difference(ours, theirs),
                        unit,
                        match,
                    ),
                ]
        if not stats:
            return CompareTeamsOutput(found=False, reason=NO_TEAM_METRICS)
        return CompareTeamsOutput(found=True, stats=stats)


def _side(match: _Match, side: Side) -> _Team:
    return match.own if side == "own" else match.opponent


def _stat(
    stat_id: str,
    name: str,
    value: StatValue,
    unit: str,
    match: _Match,
    *,
    team: str | None = None,
    player: str | None = None,
) -> Stat:
    return Stat(
        id=stat_id,
        name=name,
        value=value,
        unit=unit,
        match_id=match.match_id,
        team=team,
        player=player,
    )


def _stats(
    names: dict[str, tuple[str, str]],
    record: _Record,
    match: _Match,
    team: _Team,
    *,
    player: str | None = None,
) -> list[Stat]:
    return [
        _stat(stat_id, name, value, unit, match, team=team.name, player=player)
        for stat_id, (name, unit) in names.items()
        if (value := getattr(record, stat_id)) is not None
    ]
