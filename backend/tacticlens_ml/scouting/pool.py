"""The shared pool: profiles of the players in StatsBomb Open Data.

`python -m tacticlens_ml.scouting.pool` builds `pool.json.gz` again (1 GB of downloads the first time). The
file has sums per player and season, no events.
"""

import argparse
import gzip
import json
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from statsbombpy.config import OPEN_DATA_PATHS
from threadpoolctl import threadpool_limits

from ..fetch import fetch_json
from ..loaders import statsbomb
from ..xg.model import add_xg
from .profile import Totals, match_totals

POOL_PATH = Path(__file__).with_name("pool.json.gz")
# Five full matches. With less, one unusual match decides the profile.
MIN_MINUTES = 450


class PoolPlayer(BaseModel):
    """One player in one season of one competition."""

    profile_id: str
    player_id: str  # the ID of the source; the same person in every season
    name: str
    team: str  # the one with the most minutes
    competition: str
    season: str
    gender: str
    position: str | None
    totals: Totals


class MatchRow(BaseModel):
    """One player in one match."""

    player_id: str
    name: str
    team: str
    position: str | None
    totals: Totals


def short_position(name: str | None) -> str | None:
    """ "Right Center Back" is RCB, as in the rest of the app."""
    if name is None:
        return None
    return "GK" if name == "Goalkeeper" else "".join(word[0] for word in name.split())


def match_rows(
    records: list[dict[str, Any]], info: dict[str, Any], line_ups: list[dict[str, Any]]
) -> list[MatchRow]:
    match = add_xg(statsbomb.convert_match(records, info))
    teams = {t.team_id: t.name for t in (match.home, match.away)}
    listed = {str(p["player_id"]): p for team in line_ups for p in team["lineup"]}
    own: dict[str, list] = {p.player_id: [] for p in match.players}
    for event in match.events:
        if event.player_id in own:
            own[event.player_id].append(event)
    rows = []
    for player in match.players:
        if not player.seconds_played:
            continue
        entry = listed.get(player.player_id, {})
        rows.append(
            MatchRow(
                player_id=player.player_id,
                name=entry.get("player_nickname") or player.name,
                team=teams[player.team_id],
                position=short_position(next((p["position"] for p in entry.get("positions", [])), None)),
                totals=match_totals(own[player.player_id], player.seconds_played / 60),
            )
        )
    return rows


def combine(competition: dict[str, Any], rows: Iterable[MatchRow]) -> list[PoolPlayer]:
    """The profiles of one competition and season."""
    by_player: dict[str, list[MatchRow]] = {}
    for row in rows:
        by_player.setdefault(row.player_id, []).append(row)
    players = []
    for player_id, own in by_player.items():
        totals = sum((r.totals for r in own), Totals())
        if totals.minutes < MIN_MINUTES:
            continue
        teams, positions = Counter(), Counter()
        for r in own:
            teams[r.team] += r.totals.minutes
            if r.position:
                positions[r.position] += r.totals.minutes
        totals.minutes, totals.xg = round(totals.minutes, 1), round(totals.xg, 3)
        totals.advance_sum, totals.width_sum = round(totals.advance_sum, 1), round(totals.width_sum, 1)
        players.append(
            PoolPlayer(
                profile_id=f"sb-{competition['competition_id']}-{competition['season_id']}-{player_id}",
                player_id=player_id,
                name=own[-1].name,
                team=teams.most_common(1)[0][0],
                competition=competition["competition_name"],
                season=competition["season_name"],
                gender=competition["competition_gender"],
                position=positions.most_common(1)[0][0] if positions else None,
                totals=totals,
            )
        )
    return sorted(players, key=lambda p: p.profile_id)


def _load_rows(info: dict[str, Any]) -> list[MatchRow]:  # pragma: no cover - needs all open data
    match_id = info["match_id"]
    line_ups = fetch_json(OPEN_DATA_PATHS["lineups"].format(match_id=match_id))
    return match_rows(fetch_json(statsbomb.events_url(match_id)), info, line_ups)


def build(workers: int) -> list[PoolPlayer]:  # pragma: no cover - needs all open data
    players = []
    # One thread per process: the xG model would start one per core in each of them.
    with ProcessPoolExecutor(workers, initializer=threadpool_limits, initargs=(1,)) as executor:
        for c in statsbomb.competitions():
            matches = statsbomb.matches(c["competition_id"], c["season_id"])
            matches.sort(key=lambda m: (m["match_date"], m["match_id"]))
            rows = executor.map(_load_rows, matches, chunksize=4)
            players += combine(c, (row for match in rows for row in match))
    return players


def save(players: list[PoolPlayer], path: Path = POOL_PATH) -> None:
    text = "\n".join(p.model_dump_json() for p in players)
    path.write_bytes(gzip.compress(text.encode(), mtime=0))


@lru_cache(maxsize=1)
def load_pool(path: Path = POOL_PATH) -> tuple[PoolPlayer, ...]:
    lines = gzip.decompress(path.read_bytes()).decode().splitlines()
    return tuple(PoolPlayer(**json.loads(line)) for line in lines)


if __name__ == "__main__":  # pragma: no cover
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    pool = build(parser.parse_args().workers)
    save(pool)
    print(f"{len(pool)} profiles")
