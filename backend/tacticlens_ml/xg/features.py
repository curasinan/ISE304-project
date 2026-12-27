"""Shot -> model features: distance, angle, body part and situation."""

from collections.abc import Iterable

import numpy as np

from ..pitch import goal_angle, goal_distance
from ..schema import BodyPart, Event, SetPiece

FEATURES = ("distance", "angle", "header", "other_body_part", "free_kick")
BASELINE_FEATURES = (0, 1)  # distance and angle

_DIRECT = {SetPiece.FREE_KICK, SetPiece.CORNER}


def situation(shot: Event) -> str:
    if shot.set_piece is SetPiece.PENALTY:
        return "penalty"
    return "free_kick" if shot.set_piece in _DIRECT else "open_play"


def shot_features(shot: Event) -> tuple[float, ...]:
    """Features of one shot with coordinates. An unknown body part counts as a foot, the usual case."""
    return (
        goal_distance(shot.x, shot.y),
        goal_angle(shot.x, shot.y),
        float(shot.body_part is BodyPart.HEAD),
        float(shot.body_part is BodyPart.OTHER),
        float(situation(shot) == "free_kick"),
    )


def feature_matrix(shots: Iterable[Event]) -> np.ndarray:
    return np.array([shot_features(s) for s in shots], dtype=float).reshape(-1, len(FEATURES))
