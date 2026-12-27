"""Pitch geometry of the common schema: 105 x 68 m, the acting team attacks towards x = 105.

y = 0 is the touchline on the left of the acting team, and y = 68 the one on its right, as in the web client.
Every event is stored from the point of view of its own team.
"""

import math
from collections.abc import Sequence

LENGTH = 105.0
WIDTH = 68.0
GOAL_X = LENGTH
GOAL_Y = WIDTH / 2
GOAL_WIDTH = 7.32

# Pitch markings in metres. Providers draw them at their own coordinates, so a single scale factor would
# put, for example, the StatsBomb penalty spot at 10.5 m. Scaling between the markings keeps them exact.
_MARKS_X = (0.0, 5.5, 11.0, 16.5, 52.5, 88.5, 94.0, 99.5, 105.0)
_MARKS_Y = (0.0, 13.84, 24.84, 30.34, 37.66, 43.16, 54.16, 68.0)


def _scale(value: float, source: Sequence[float], target: Sequence[float]) -> float:
    if value <= source[0]:
        return target[0]
    for i in range(1, len(source)):
        if value <= source[i]:
            share = (value - source[i - 1]) / (source[i] - source[i - 1])
            return target[i - 1] + share * (target[i] - target[i - 1])
    return target[-1]


def from_marks(x: float, y: float, marks_x: Sequence[float], marks_y: Sequence[float]) -> tuple[float, float]:
    """Convert a provider point to metres; `marks_*` are the provider's coordinates of the pitch markings.

    Points outside the pitch are moved to its edge.
    """
    return _scale(x, marks_x, _MARKS_X), _scale(y, marks_y, _MARKS_Y)


def clip(x: float, y: float) -> tuple[float, float]:
    return min(max(x, 0.0), LENGTH), min(max(y, 0.0), WIDTH)


def flip(x: float, y: float) -> tuple[float, float]:
    """The same point seen by the other team."""
    return LENGTH - x, WIDTH - y


def goal_distance(x: float, y: float) -> float:
    """Metres to the centre of the opponent's goal line."""
    return math.hypot(GOAL_X - x, GOAL_Y - y)


def goal_angle(x: float, y: float) -> float:
    """Angle in radians between the two posts of the opponent's goal, seen from the point."""
    dx, dy = GOAL_X - x, abs(GOAL_Y - y)
    half = GOAL_WIDTH / 2
    return abs(math.atan2(dy + half, dx) - math.atan2(dy - half, dx))
