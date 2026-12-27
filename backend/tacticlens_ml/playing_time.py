"""Seconds played per player, from the starting line-ups and the changes during the match."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import NamedTuple

from .schema import SHOOTOUT_PERIOD


class Change(NamedTuple):
    period: int
    seconds: float
    player_id: str
    on: bool


def seconds_played(
    starters: Iterable[str], changes: Iterable[Change], period_seconds: Mapping[int, float]
) -> dict[str, float]:
    """Sum the time on the pitch over all periods, stoppage time included, the shootout excluded."""
    lengths = {p: s for p, s in sorted(period_seconds.items()) if p != SHOOTOUT_PERIOD}
    offsets, total = {}, 0.0
    for period, length in lengths.items():
        offsets[period] = total
        total += length

    entered = dict.fromkeys(starters, 0.0)
    played: dict[str, float] = defaultdict(float)
    for change in sorted(changes, key=lambda c: (c.period, c.seconds)):
        if change.period not in offsets:
            continue
        now = offsets[change.period] + min(change.seconds, lengths[change.period])
        if change.on:
            entered.setdefault(change.player_id, now)
        elif change.player_id in entered:
            played[change.player_id] += now - entered.pop(change.player_id)
    for player_id, start in entered.items():
        played[player_id] += total - start
    return dict(played)
