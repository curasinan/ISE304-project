"""The player summaries of a season (FR-12), from the stored metrics of its matches.

So a season has the values of the match pages, and follows them when the match data change (FR-13).
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.match_metrics import line_up, match_metrics
from app.metrics import Values, percent
from app.models import Match

_SUMS = ("passes", "progressive_passes", "shots", "shots_on_target", "goals")


def _total(rows: list[Values], name: str) -> float | None:
    """Null when one match has no value: a part of the sum would look like the total."""
    values = [r[name] for r in rows]
    return None if None in values else sum(values)


def _completed(row: Values) -> int:
    # Exact: the percentage has one decimal, and nobody plays 1,000 passes in a match.
    return round(row["passes"] * (row["passing_accuracy"] or 0) / 100)


def season_summary(db: Session, season_id: str) -> dict:
    matches = db.scalars(
        select(Match).filter_by(season_id=season_id).order_by(Match.match_date, Match.match_id)
    ).all()
    rows: dict[tuple[str, str], list[Values]] = defaultdict(list)
    names = {}
    for match in matches:
        players = match_metrics(db, match)["players"]
        for a in line_up(db, match.match_id):
            values = players[a.player_id]
            if values["minutes"] == 0 and not values["passes"] and not values["shots"]:
                continue  # on the bench
            team = match.home_team if a.side == "home" else match.away_team
            rows[team, a.player_id].append(values)
            names[a.player_id] = a.player.name
    players = []
    for (team, player_id), of_player in rows.items():
        sums = {name: _total(of_player, name) for name in _SUMS}
        xg = _total(of_player, "xg")
        players.append(
            {
                "player_id": player_id,
                "name": names[player_id],
                "team_name": team,
                "matches": len(of_player),
                "minutes": _total(of_player, "minutes"),
                **sums,
                "passing_accuracy": percent(sum(map(_completed, of_player)), sums["passes"]),
                "xg": None if xg is None else round(xg, 2),
            }
        )
    players.sort(key=lambda p: (p["team_name"], -(p["minutes"] or 0), p["name"], p["player_id"]))
    return {"matches": len(matches), "players": players}
