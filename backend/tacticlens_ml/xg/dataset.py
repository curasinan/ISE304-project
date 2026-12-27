"""Build the shot tables: training data, held-out tournaments and the external dataset."""

from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from typing import Any

import pandas as pd

from ..fetch import fetch_json
from ..loaders import statsbomb, wyscout
from ..schema import SHOOTOUT_PERIOD, Event, EventType, ShotOutcome
from .features import FEATURES, shot_features, situation

# Chosen before any model was trained: the latest complete men's and women's tournaments.
HELD_OUT = {
    ("FIFA World Cup", "2022"),
    ("UEFA Euro", "2024"),
    ("UEFA Women's Euro", "2025"),
}


def shot_rows(shots: Iterable[Event], **labels: Any) -> tuple[list[dict[str, Any]], int]:
    """Table rows of the usable shots, and the number dropped for missing coordinates.

    Penalty shootouts are not part of the match and are left out.
    """
    rows, dropped = [], 0
    for shot in shots:
        if shot.period == SHOOTOUT_PERIOD:
            continue
        if shot.x is None or shot.y is None:
            dropped += 1
            continue
        rows.append(
            {
                **labels,
                "shot_id": shot.event_id,
                **dict(zip(FEATURES, shot_features(shot), strict=True)),
                "situation": situation(shot),
                "body_part": shot.body_part.value if shot.body_part else None,
                "provider_xg": shot.provider_xg,
                "goal": shot.shot_outcome is ShotOutcome.GOAL,
            }
        )
    return rows, dropped


def _statsbomb_match(info: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    records = fetch_json(statsbomb.events_url(info["match_id"]))
    shots = [statsbomb.convert_event(r) for r in records if r["type"]["name"] == "Shot"]
    return shot_rows(shots, **info)


def _wyscout_match(match: tuple[str, str]) -> tuple[list[dict[str, Any]], int]:
    match_id, competition = match
    records = fetch_json(wyscout.events_url(match_id))["events"]
    shots = [s for s in map(wyscout.convert_shot, records) if s is not None]
    assert all(s.type is EventType.SHOT for s in shots)  # noqa: S101 - a check for the type checker
    return shot_rows(shots, match_id=int(match_id), competition=competition, season="", gender="male")


def _table(convert: Callable, matches: list, workers: int) -> pd.DataFrame:
    with ProcessPoolExecutor(workers) as pool:
        parts = list(pool.map(partial(convert), matches, chunksize=16))
    table = pd.DataFrame([row for rows, _ in parts for row in rows])
    table.attrs = {"matches": len(matches), "dropped": sum(dropped for _, dropped in parts)}
    return table


def statsbomb_shots(workers: int = 4) -> pd.DataFrame:
    matches = {}
    for c in statsbomb.competitions():
        for m in statsbomb.matches(c["competition_id"], c["season_id"]):
            matches[m["match_id"]] = {
                "match_id": m["match_id"],
                "competition": c["competition_name"],
                "season": c["season_name"],
                "gender": c["competition_gender"],
            }
    return _table(_statsbomb_match, list(matches.values()), workers)


def wyscout_shots(workers: int = 4) -> pd.DataFrame:
    return _table(_wyscout_match, list(wyscout.match_index().items()), workers)


def is_held_out(table: pd.DataFrame) -> pd.Series:
    keys = pd.Series(list(zip(table["competition"], table["season"], strict=True)), index=table.index)
    return keys.isin(HELD_OUT)
