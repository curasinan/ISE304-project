"""Stand-ins for the metrics provider, used by the tool and assistant unit tests.

``SpyProvider`` implements the ``MetricsProvider`` interface. A test writes down
what each tool returns (an output, an exception to raise, or a number of seconds
to wait first) and can read afterwards which calls arrived.
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from tacticlens_ai.auth import AuthContext, Membership
from tacticlens_ai.tools.schemas import Stat, ToolOutput

MATCH = "m-001"
TEAM = "t-01"
COACH = AuthContext(user_id="u-01", memberships=(Membership(team_id=TEAM, role="coach"),))
ANALYST = AuthContext(user_id="u-02", memberships=(Membership(team_id=TEAM, role="analyst"),))
PLAYER = AuthContext(user_id="u-03", memberships=(Membership(team_id=TEAM, role="player"),))
OUTSIDER = AuthContext(user_id="u-09", memberships=(Membership(team_id="t-02", role="coach"),))


def stat(stat_id: str, value: int | float, **changes: Any) -> Stat:
    values: dict[str, Any] = {
        "id": stat_id,
        "name": stat_id.replace("_", " ").capitalize(),
        "value": value,
        "unit": "",
        "match_id": MATCH,
        "team": "Kartal SK",
    }
    values.update(changes)
    return Stat(**values)


def data(*stats: Stat) -> ToolOutput:
    return ToolOutput(found=True, stats=stats)


def nothing(reason: str = "No data for this match.") -> ToolOutput:
    return ToolOutput(found=False, reason=reason)


TEAM_METRICS = data(
    stat("possession", 54.3, name="Possession", unit="%"),
    stat("passing_accuracy", 81.2, name="Passing accuracy", unit="%"),
    stat("ppda", 9.8, name="PPDA"),
    stat("field_tilt", 58.1, name="Field tilt", unit="%"),
)
SHOTS = data(
    stat("shots", 14, name="Shots"),
    stat("shots_on_target", 6, name="Shots on target"),
    stat("goals", 2, name="Goals"),
    stat("xg", 1.87, name="xG"),
)


@dataclass(frozen=True)
class Slow:
    """The provider answers only after this many seconds."""

    seconds: float
    then: ToolOutput = TEAM_METRICS


Planned = ToolOutput | BaseException | Slow | Any


@dataclass
class SpyProvider:
    access: bool | Exception | Slow = True
    team_metrics_result: Planned = TEAM_METRICS
    shots_result: Planned = SHOTS
    player_summary_result: Planned = field(default_factory=nothing)
    compare_teams_result: Planned = field(default_factory=nothing)
    calls: list[tuple[str, Any, AuthContext]] = field(default_factory=list)
    running: int = 0
    most_running: int = 0
    waiting: asyncio.Event = field(default_factory=asyncio.Event)  # a Slow answer has begun

    def called(self, name: str) -> list[Any]:
        return [args for called, args, _ in self.calls if called == name]

    async def _play(self, name: str, args: Any, ctx: AuthContext, planned: Planned) -> Any:
        self.calls.append((name, args, ctx))
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        try:
            await asyncio.sleep(0)
            if isinstance(planned, Slow):
                self.waiting.set()
                await asyncio.sleep(planned.seconds)
                planned = planned.then
            if isinstance(planned, BaseException):
                raise planned
            return planned
        finally:
            self.running -= 1

    async def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool:
        return await self._play("check_access", (match_id, team_id), ctx, self.access)

    async def team_metrics(self, args: Any, ctx: AuthContext) -> Any:
        return await self._play("team_metrics", args, ctx, self.team_metrics_result)

    async def shots(self, args: Any, ctx: AuthContext) -> Any:
        return await self._play("shots", args, ctx, self.shots_result)

    async def player_summary(self, args: Any, ctx: AuthContext) -> Any:
        return await self._play("player_summary", args, ctx, self.player_summary_result)

    async def compare_teams(self, args: Any, ctx: AuthContext) -> Any:
        return await self._play("compare_teams", args, ctx, self.compare_teams_result)


class HalfAProvider:
    """Not a metrics provider: it has only one of the five methods."""

    async def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool:
        return True


class PlainMethodsProvider:
    """Has the five methods, but none of them can be awaited."""

    def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool:
        return True

    def team_metrics(self, args: Any, ctx: AuthContext) -> ToolOutput:
        return TEAM_METRICS

    shots = player_summary = compare_teams = team_metrics


class OtherArgumentsProvider(SpyProvider):
    async def shots(self, match_id: str, team: str, period: str) -> ToolOutput:  # type: ignore[override]
        return SHOTS
