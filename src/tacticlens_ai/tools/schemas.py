"""Typed input and output of the metric tools (FR-23).

The assistant reads match statistics only through these schemas. The backend
implements the functions behind them (docs/contracts.md, section 3); until then
``tacticlens_ai.tools.fake`` returns fixed sample data in the same shapes.
"""

import unicodedata
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    model_validator,
)

# The two teams of a match, seen from the team that asks: "own" is the team whose
# library holds the match, "opponent" is the other one.
Side = Literal["own", "opponent"]

# No statistic of a match is anywhere near this; a value beyond it is a fault of its source.
MAX_VALUE = 10**12
MAX_STATS = 100

# A count is an int and stays one (12 shots, never 12.0). Other values are floats in the
# rounding the user is to see. No text, no true/false, no infinity.
StatValue = (
    Annotated[int, Field(strict=True, ge=-MAX_VALUE, le=MAX_VALUE)]
    | Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-MAX_VALUE, le=MAX_VALUE)]
)


def _one_line(text: str) -> str:
    # Control characters and line or paragraph separators: no text of a tool result can
    # start a "new line" in front of the model or in a log.
    if any(unicodedata.category(char) in ("Cc", "Zl", "Zp") for char in text):
        raise ValueError("the text has to be a single line without control characters")
    return text


def _line(max_length: int, min_length: int = 1) -> type[str]:
    """A single line of text. Every text of a tool result reaches the model, so it is short."""
    return Annotated[  # type: ignore[return-value]
        str,
        StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length),
        AfterValidator(_one_line),
    ]


class Stat(BaseModel):
    """One statistic: what the answer of the assistant is built from and checked against."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: _line(64)  # stable identifier, e.g. "ppda"
    # Display name, e.g. "PPDA"; the name of a difference names both teams.
    name: _line(200)
    value: StatValue
    unit: _line(16, min_length=0) = ""  # "%", or empty
    match_id: _line(100)
    team: _line(80) | None = None  # display name of the team the value belongs to
    player: _line(80) | None = None  # display name of the player the value belongs to


class ToolOutput(BaseModel):
    """What every tool returns: statistics, or the reason why there are none.

    Missing data is ``found = False`` with a reason. It is never an exception, an
    empty success or a list of zeros (FR-26, UC-11 A2).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    found: StrictBool
    reason: _line(300, min_length=0) | None = None
    stats: tuple[Stat, ...] = Field(default=(), max_length=MAX_STATS)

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
