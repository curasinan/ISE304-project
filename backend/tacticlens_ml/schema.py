"""The common match schema that every loader produces and every metric reads."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SHOOTOUT_PERIOD = 5

X = Annotated[float, Field(ge=0, le=105)]
Y = Annotated[float, Field(ge=0, le=68)]


class EventType(StrEnum):
    """The fixed list of event types. A source event without a counterpart is kept as OTHER."""

    PASS = "pass"  # noqa: S105 - not a password
    SHOT = "shot"
    OWN_GOAL = "own_goal"  # stored for the team that conceded it
    CARRY = "carry"
    DRIBBLE = "dribble"
    TACKLE = "tackle"
    INTERCEPTION = "interception"
    CHALLENGE = "challenge"  # a defender beaten by a dribble, or another duel on the ground
    FOUL = "foul"
    AERIAL = "aerial"
    CLEARANCE = "clearance"
    BLOCK = "block"
    RECOVERY = "recovery"
    BALL_LOST = "ball_lost"
    GOALKEEPER = "goalkeeper"
    CARD = "card"
    SUBSTITUTION = "substitution"
    OTHER = "other"


class SetPiece(StrEnum):
    KICK_OFF = "kick_off"
    GOAL_KICK = "goal_kick"
    CORNER = "corner"
    FREE_KICK = "free_kick"
    THROW_IN = "throw_in"
    PENALTY = "penalty"


class BodyPart(StrEnum):
    LEFT_FOOT = "left_foot"
    RIGHT_FOOT = "right_foot"
    FOOT = "foot"  # the source does not say which one
    HEAD = "head"
    OTHER = "other"


class ShotOutcome(StrEnum):
    GOAL = "goal"
    SAVED = "saved"
    BLOCKED = "blocked"
    POST = "post"  # or the crossbar
    OFF_TARGET = "off_target"
    OTHER = "other"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Event(Strict):
    event_id: str
    type: EventType
    period: int = Field(ge=1, le=5)
    seconds: float = Field(ge=0, description="Seconds since the start of the period")
    team_id: str | None = None
    player_id: str | None = None
    related_player_id: str | None = Field(None, description="Pass receiver, or the player coming on")
    x: X | None = None
    y: Y | None = None
    end_x: X | None = None
    end_y: Y | None = None
    completed: bool | None = Field(None, description="Passes only: did it reach a team mate")
    set_piece: SetPiece | None = None
    body_part: BodyPart | None = None
    shot_outcome: ShotOutcome | None = None
    provider_xg: float | None = Field(None, ge=0, le=1, description="xG of the data provider, for comparison")
    xg: float | None = Field(None, ge=0, le=1, description="xG of the TacticLens model")

    @model_validator(mode="after")
    def _type_fields(self) -> Self:
        if self.type is EventType.PASS and (self.completed is None or self.team_id is None):
            raise ValueError("a pass needs team_id and completed")
        if self.type is EventType.SHOT and (self.shot_outcome is None or self.team_id is None):
            raise ValueError("a shot needs team_id and shot_outcome")
        return self


class Player(Strict):
    player_id: str
    name: str
    team_id: str
    seconds_played: float | None = Field(None, ge=0, description="None when the source has no line-ups")


class Team(Strict):
    team_id: str
    name: str


class Match(Strict):
    match_id: str
    source: str
    attribution: str
    competition: str | None = None
    season: str | None = None
    match_date: date | None = None
    home: Team
    away: Team
    players: list[Player]
    events: list[Event]
    source_event_count: int = Field(ge=0, description="Event records in the source file")
    has_tracking: bool = Field(False, description="The loader of the source has `load_tracking`")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(self.events) != self.source_event_count:
            raise ValueError(f"{len(self.events)} events imported, the source has {self.source_event_count}")
        teams = {self.home.team_id, self.away.team_id}
        if unknown := {e.team_id for e in self.events if e.team_id is not None} - teams:
            raise ValueError(f"events of unknown teams: {sorted(unknown)}")
        return self

    def opponent(self, team_id: str) -> str:
        if team_id == self.home.team_id:
            return self.away.team_id
        if team_id == self.away.team_id:
            return self.home.team_id
        raise KeyError(team_id)
