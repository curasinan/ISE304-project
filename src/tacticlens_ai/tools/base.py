"""The interface the AI layer needs from the metrics engine (docs/contracts.md, section 3).

The backend implements ``MetricsProvider``; the AI layer never computes a metric
and never reads match data in another way. Which implementation is used is one
configuration value, ``TACTICLENS_METRICS_PROVIDER=module:Class``.
"""

import importlib
import inspect
from typing import Protocol, runtime_checkable

from tacticlens_ai.auth.base import AuthContext
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    CompareTeamsOutput,
    PlayerSummaryInput,
    PlayerSummaryOutput,
    ShotsInput,
    ShotsOutput,
    TeamMetricsInput,
    TeamMetricsOutput,
)

_SETTING = "TACTICLENS_METRICS_PROVIDER"
# Each method with the names of the arguments it is called with, by position.
_METHODS = {
    "check_access": ("match_id", "team_id", "ctx"),
    "team_metrics": ("args", "ctx"),
    "shots": ("args", "ctx"),
    "player_summary": ("args", "ctx"),
    "compare_teams": ("args", "ctx"),
}


class MetricsUnavailable(Exception):
    """The metrics provider failed or did not answer. This is not "no data"."""

    code = "metrics_unavailable"

    def __init__(self, operation: str) -> None:
        super().__init__(f"The metrics provider failed in {operation}.")
        self.operation = operation


@runtime_checkable
class MetricsProvider(Protocol):
    """Every method gets the caller: the tools run with the permissions of the user."""

    async def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool:
        """Is the match in the library of this team and visible to this user?"""

    async def team_metrics(self, args: TeamMetricsInput, ctx: AuthContext) -> TeamMetricsOutput: ...

    async def shots(self, args: ShotsInput, ctx: AuthContext) -> ShotsOutput: ...

    async def player_summary(
        self, args: PlayerSummaryInput, ctx: AuthContext
    ) -> PlayerSummaryOutput: ...

    async def compare_teams(
        self, args: CompareTeamsInput, ctx: AuthContext
    ) -> CompareTeamsOutput: ...


def load_metrics_provider(spec: str) -> MetricsProvider:
    """Create the provider that the setting names, or say why that is not possible."""
    module_name, _, class_name = spec.partition(":")
    if not module_name or not class_name:
        raise ValueError(f"{_SETTING} has to have the form module:Class.")
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise ValueError(
            f"{_SETTING}: the module {module_name!r} cannot be imported ({type(error).__name__})."
        ) from error
    factory = getattr(module, class_name, None)
    if factory is None:
        raise ValueError(f"{_SETTING}: the module {module_name!r} has no {class_name!r}.")
    try:
        provider = factory()
    except Exception as error:
        raise ValueError(
            f"{_SETTING}: {class_name!r} cannot be created without arguments "
            f"({type(error).__name__})."
        ) from error
    # What would otherwise fail at the first question of a user fails when the service starts.
    for name, arguments in _METHODS.items():
        method = getattr(provider, name, None)
        if not callable(method):
            raise ValueError(f"{_SETTING}: {class_name!r} has no method {name}.")
        if not inspect.iscoroutinefunction(method):
            raise ValueError(f"{_SETTING}: {name} of {class_name!r} has to be an async method.")
        try:
            inspect.signature(method).bind(*arguments)
        except TypeError:
            raise ValueError(
                f"{_SETTING}: {name} of {class_name!r} does not take the arguments "
                f"({', '.join(arguments)})."
            ) from None
    return provider
