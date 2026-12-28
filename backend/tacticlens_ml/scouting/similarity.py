"""The k most similar players (WBS-8.2, FR-33).

Each measure is divided by its spread among the players of the pool, so that 10 passes and 0.1 xG can be
compared. The distance of two players is the root of the mean squared difference over the measures that
both have. The score is 1 / (1 + distance): 1 for the same profile, 0.5 when the players are one standard
deviation apart in the average measure. It is not a percentage.
"""

from collections.abc import Hashable, Iterable, Sequence
from functools import lru_cache
from typing import NamedTuple

import numpy as np

from .pool import load_pool
from .profile import MEASURES, profile

# With fewer measures in common, two players look alike by chance.
MIN_SHARED = 6


class Candidate(NamedTuple):
    key: Hashable
    person: Hashable  # the same for all seasons of one player
    profile: dict[str, float | None]


class Similar(NamedTuple):
    key: Hashable
    score: float


def as_row(values: dict[str, float | None]) -> list[float]:
    return [np.nan if values[name] is None else values[name] for name in MEASURES]


@lru_cache(maxsize=1)
def spread() -> np.ndarray:
    """The standard deviation of each measure in the pool."""
    return np.nanstd([as_row(profile(p.totals, "statsbomb")) for p in load_pool()], axis=0)


def scores(target: Sequence[float], rows: np.ndarray, scale: np.ndarray) -> np.ndarray:
    """The score of each row; NaN when it has too few measures in common with the target."""
    squares = ((rows - np.asarray(target)) / scale) ** 2
    shared = (~np.isnan(squares)).sum(axis=1)
    distance = np.sqrt(np.nansum(squares, axis=1) / np.maximum(shared, 1))
    return np.where(shared >= MIN_SHARED, 1 / (1 + distance), np.nan)


def most_similar(
    target: Candidate, candidates: Iterable[Candidate], k: int, scale: np.ndarray | None = None
) -> list[Similar]:
    """The best k, the most similar first. A person appears once, with the best season, the target never."""
    others = [c for c in candidates if c.person != target.person]
    if not others:
        return []
    values = scores(
        as_row(target.profile),
        np.array([as_row(c.profile) for c in others]),
        spread() if scale is None else scale,
    )
    found, seen = [], set()
    for i in np.argsort(-values, kind="stable"):  # NaN comes last
        if np.isnan(values[i]) or len(found) == k:
            break
        if others[i].person not in seen:
            seen.add(others[i].person)
            found.append(Similar(others[i].key, float(values[i])))
    return found
