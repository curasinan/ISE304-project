"""Typed input and output of the metric tools (FR-23).

The assistant reads match statistics only through these schemas. The backend
implements the functions behind them (docs/contracts.md, section 3); until then
``tacticlens_ai.tools.fake`` returns fixed sample data in the same shapes.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

# The two teams of a match, seen from the team that asks: "own" is the team whose
# library holds the match, "opponent" is the other one.
Side = Literal["own", "opponent"]

# A count is an int and stays one (12 shots, never 12.0). Other values are floats in the
# rounding the user is to see. No text, no true/false, no infinity.
StatValue = (
    Annotated[int, Field(strict=True)] | Annotated[float, Field(strict=True, allow_inf_nan=False)]
)


class Stat(BaseModel):
    """One statistic: what the answer of the assistant is built from and checked against."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)  # stable identifier, e.g. "ppda"
    name: str = Field(min_length=1)  # display name, e.g. "PPDA"
    value: StatValue
    unit: str = ""  # "%", or empty
    match_id: str = Field(min_length=1)
    team: str | None = None  # display name of the team the value belongs to
    player: str | None = None  # display name of the player the value belongs to


class ToolOutput(BaseModel):
    """What every tool returns: statistics, or the reason why there are none.

    Missing data is ``found = False`` with a reason. It is never an exception, an
    empty success or a list of zeros (FR-26, UC-11 A2).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    found: StrictBool
    reason: str | None = None
    stats: tuple[Stat, ...] = ()

    @model_validator(mode="after")
    def _data_or_reason(self) -> Self:
        if self.found:
            if not self.stats:
                raise ValueError("an output with found = true needs at least one statistic")
            if self.reason is not None:
                raise ValueError("an output with found = true has no reason")
        else:
            if self.stats:
                raise ValueError("an output with found = false has no statistics")
            if not (self.reason or "").strip():
                raise ValueError("an output with found = false needs a reason")
        return self


class TeamMetricsOutput(ToolOutput):
    """Possession, passing accuracy, PPDA and field tilt of one team in one match."""


class ShotsOutput(ToolOutput):
    """Shots, shots on target, goals and xG of one team in one match."""


class PlayerSummaryOutput(ToolOutput):
    """Minutes, passes, progressive passes, shots, goals and xG of one player in one match."""


class CompareTeamsOutput(ToolOutput):
    """The statistics of both teams of one match and their differences."""


class ToolInput(BaseModel):
    """Every tool call is for one match in the library of one team.

    These two fields are filled in by the assistant from the request. The model
    never sees them and cannot send them (see ``tacticlens_ai.tools.registry``).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    match_id: str = Field(min_length=1)
    team_id: str = Field(min_length=1)  # the team whose library holds the match


_SIDE = Field(
    description=(
        'Which team of the match: "own" is the team of the user (we, us, our team), '
        '"opponent" is the other team.'
    )
)


class TeamMetricsInput(ToolInput):
    team: Side = _SIDE


class ShotsInput(ToolInput):
    team: Side = _SIDE


class PlayerSummaryInput(ToolInput):
    player: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ] = Field(
        description=(
            "Name of the player as the user wrote it: the full name, or the first name or "
            "the surname alone. Players of both teams are searched."
        )
    )


class CompareTeamsInput(ToolInput):
    pass
