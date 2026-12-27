"""Tracking data: where every player and the ball were, frame by frame.

A match has about 140,000 frames, so they are kept in arrays and apart from `Match`.
"""

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel

from .pitch import LENGTH, WIDTH


class PlayerPosition(BaseModel):
    player_id: str
    x: float
    y: float


class TrackingFrame(BaseModel):
    period: int
    seconds: float
    ball_x: float | None
    ball_y: float | None
    positions: list[PlayerPosition]  # only the players on the pitch


@dataclass(frozen=True, eq=False)
class Tracking:
    """All frames of a match, in metres on the 105 x 68 pitch.

    Other than an event, a frame has one point of view: the home team attacks towards x = 105 in every
    period, with y = 0 on its left. `flip` gives the view of the away team. A point can be outside the
    pitch. `seconds` runs on the same clock as the events of the match. An unknown position is NaN.
    """

    match_id: str
    attribution: str
    player_ids: tuple[str, ...]
    period: np.ndarray  # (frames,)
    seconds: np.ndarray  # (frames,)
    ball: np.ndarray  # (frames, 2)
    players: np.ndarray  # (frames, players, 2)

    def __post_init__(self) -> None:
        frames = len(self.period)
        shapes = (self.seconds.shape, self.ball.shape, self.players.shape)
        if shapes != ((frames,), (frames, 2), (frames, len(self.player_ids), 2)):
            raise ValueError(f"arrays of different length: {frames} periods, {shapes}")

    def __len__(self) -> int:
        return len(self.period)

    def between(self, period: int, start: float, end: float) -> "Tracking":
        """The frames of one sequence, both ends included."""
        keep = (self.period == period) & (self.seconds >= start) & (self.seconds <= end)
        return Tracking(
            self.match_id,
            self.attribution,
            self.player_ids,
            self.period[keep],
            self.seconds[keep],
            self.ball[keep],
            self.players[keep],
        )

    def frames(self, step: int = 1) -> Iterator[TrackingFrame]:
        """Every `step`-th frame as plain data, for the database or the web client."""
        for i in range(0, len(self), step):
            ball_x, ball_y = (None if np.isnan(v) else round(float(v), 2) for v in self.ball[i])
            yield TrackingFrame(
                period=int(self.period[i]),
                seconds=round(float(self.seconds[i]), 2),
                ball_x=ball_x,
                ball_y=ball_y,
                positions=[
                    PlayerPosition(player_id=p, x=round(float(x), 2), y=round(float(y), 2))
                    for p, (x, y) in zip(self.player_ids, self.players[i], strict=True)
                    if not np.isnan(x)
                ],
            )


def flip_where(points: np.ndarray, turn: np.ndarray) -> np.ndarray:
    """Turn the pitch around in the frames where `turn` is true."""
    turn = turn.reshape(-1, *[1] * (points.ndim - 1))
    return np.where(turn, np.array([LENGTH, WIDTH]) - points, points)
