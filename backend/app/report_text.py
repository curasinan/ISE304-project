"""The content of a report, made from the metrics of its matches (WBS-7.1; FR-28, FR-29).

The sentences are built by rules, so every number in them is a computed statistic. A language
model can write them later through the gateway of the AI layer (docs/contracts.md, section 4): it
would replace the lists of sentences, and the tables would stay as they are.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import fmean

from app.models import Event, Match

METRICS = [
    ("possession", "Possession", "%"),
    ("passes", "Passes", ""),
    ("passing_accuracy", "Passing accuracy", "%"),
    ("progressive_passes", "Progressive passes", ""),
    ("shots", "Shots", ""),
    ("shots_on_target", "Shots on target", ""),
    ("goals", "Goals", ""),
    ("xg", "Expected goals (xG)", ""),
    ("ppda", "PPDA", ""),
    ("field_tilt", "Field tilt", "%"),
]


@dataclass
class MatchData:
    match: Match
    metrics: dict
    shots: Sequence[Event]
    names: dict[str, str]  # of the players, by ID


def show(value: float | int | None, unit: str = "") -> str:
    return "not available" if value is None else f"{value:g}{unit}"


def _xg(shots: Sequence[Event]) -> float | None:
    values = [s.xg for s in shots]
    return None if not values or None in values else round(sum(values), 2)


def _best(players: dict, ids: Sequence[str], metric: str) -> tuple[str, float] | None:
    """The player with the highest value; nobody when it is zero or not available."""
    found = [(players[i][metric], i) for i in ids if players[i].get(metric)]
    if not found:
        return None
    value, player_id = max(found, key=lambda pair: pair[0])
    return player_id, value


def _shot_rows(shots: Sequence[Event], column: int) -> list[dict]:
    return [
        {"column": column, "x": s.x, "y": s.y, "outcome": s.outcome, "xg": s.xg}
        for s in shots
        if s.x is not None and s.y is not None
    ]


def post_match(data: MatchData, side_of: dict[str, str]) -> dict:
    """side_of: the side of each player of the line-up."""
    m, teams, players = data.match, data.metrics["teams"], data.metrics["players"]
    names = {"home": m.home_team, "away": m.away_team}
    shots = {s: [e for e in data.shots if e.side == s] for s in names}
    ids = {s: [p for p, side in side_of.items() if side == s] for s in names}

    if m.home_score == m.away_score:
        result = f"{m.home_team} and {m.away_team} drew {m.home_score}-{m.away_score}"
    else:
        winner, loser = names["home"], names["away"]
        if m.home_score < m.away_score:
            winner, loser = loser, winner
        high, low = max(m.home_score, m.away_score), min(m.home_score, m.away_score)
        result = f"{winner} beat {loser} {high}-{low}"
    summary = [f"{result} on {m.match_date:%d %B %Y}."]
    home, away = teams["home"], teams["away"]
    if home["possession"] is not None:
        summary.append(
            f"{names['home']} had {show(home['possession'], '%')} of the passes (possession), "
            f"{names['away']} {show(away['possession'], '%')}."
        )
    if None not in (home["xg"], away["xg"]):
        summary.append(
            f"The chances were worth {show(home['xg'])} xG for {names['home']} and "
            f"{show(away['xg'])} xG for {names['away']}."
        )

    about_shots = []
    for side, name in names.items():
        v = teams[side]
        goals = "1 goal" if v["goals"] == 1 else f"{v['goals']} goals"
        line = f"{name}: {v['shots']} shots, {v['shots_on_target']} on target, {goals}"
        about_shots.append(f"{line}, xG {show(v['xg'])}.")
        halves = [_xg([s for s in shots[side] if s.period == p]) for p in (1, 2)]
        if None not in halves:
            about_shots.append(
                f"{name} created {show(halves[0])} xG in the first half and "
                f"{show(halves[1])} in the second."
            )
        rated = [s for s in shots[side] if s.xg is not None]
        if rated:
            top = max(rated, key=lambda s: s.xg)
            about_shots.append(
                f"Best chance of {name}: {data.names.get(top.player_id, 'unknown player')}, "
                f"minute {top.minute}, xG {show(top.xg)} ({top.outcome.replace('_', ' ')})."
            )
    if None in (home["xg"], away["xg"]):
        about_shots.append("The xG values of this match are not complete yet.")

    return {
        "summary": summary,
        "columns": list(names.values()),
        "key_metrics": [
            {"id": i, "name": n, "unit": u, "values": [home[i], away[i]]} for i, n, u in METRICS
        ],
        "shots_and_xg": about_shots,
        "shots": _shot_rows(shots["home"], 0) + _shot_rows(shots["away"], 1),
        "tactical_observations": _compare(names, teams, players, ids, data.names),
    }


def _compare(names: dict, teams: dict, players: dict, ids: dict, player_names: dict) -> list[str]:
    notes = []

    def leader(metric: str, gap: float, *, lowest: bool = False) -> tuple[str, str] | None:
        """The side that is ahead by at least the gap, and the other one."""
        a, b = teams["home"][metric], teams["away"][metric]
        if a is None or b is None or round(abs(a - b), 2) < gap:
            return None
        return ("home", "away") if (a > b) != lowest else ("away", "home")

    if ahead := leader("ppda", 1, lowest=True):
        one, other = ahead
        notes.append(
            f"{names[one]} pressed more intensively: PPDA {show(teams[one]['ppda'])} against "
            f"{show(teams[other]['ppda'])} (a lower value means more pressing)."
        )
    if ahead := leader("field_tilt", 5):
        one, _ = ahead
        notes.append(
            f"{names[one]} controlled the territory with a field tilt of "
            f"{show(teams[one]['field_tilt'], '%')}."
        )
    if ahead := leader("progressive_passes", 5):
        one, other = ahead
        notes.append(
            f"{names[one]} moved the ball forward more often: "
            f"{teams[one]['progressive_passes']} progressive passes against "
            f"{teams[other]['progressive_passes']}."
        )
    for side, name in names.items():
        goals, xg = teams[side]["goals"], teams[side]["xg"]
        if xg is not None and abs(goals - xg) >= 1:
            more = "more" if goals > xg else "fewer"
            notes.append(
                f"{name} scored {more} goals than its chances: {goals} from {show(xg)} xG."
            )
        if best := _best(players, ids[side], "progressive_passes"):
            notes.append(
                f"Most progressive passes for {name}: {player_names[best[0]]} ({show(best[1])})."
            )
    return notes or ["The statistics of the two teams are close to each other."]


def scouting(opponent: str, matches: Sequence[MatchData]) -> dict:
    """Averages over the matches of the opponent; the other teams are not described."""
    own, against, shots, scorers = [], [], [], Counter()
    results = Counter()
    names: dict[str, str] = {}
    for d in matches:
        side = side_in(d.match, opponent)
        other = "away" if side == "home" else "home"
        own.append(d.metrics["teams"][side])
        against.append(d.metrics["teams"][other])
        shots += [s for s in d.shots if s.side == side]
        scored, conceded = d.match.home_score, d.match.away_score
        if side == "away":
            scored, conceded = conceded, scored
        results["won" if scored > conceded else "lost" if scored < conceded else "drawn"] += 1
        names |= d.names
    for s in shots:
        if s.player_id and s.xg is not None:
            scorers[s.player_id] += s.xg

    def average(rows: list[dict], metric: str) -> float | None:
        values = [row[metric] for row in rows if row[metric] is not None]
        return round(fmean(values), 2 if metric == "xg" else 1) if values else None

    n = len(matches)
    played = "1 match" if n == 1 else f"{n} matches"
    dates = sorted(d.match.match_date for d in matches)
    period = f"{dates[0]:%d %B %Y}"
    if dates[-1] != dates[0]:
        period += f" to {dates[-1]:%d %B %Y}"
    summary = [
        f"This report uses {played} of {opponent} from the team's library ({period}).",
        f"Results of {opponent}: {results['won']} won, {results['drawn']} drawn, "
        f"{results['lost']} lost.",
    ]
    if n > 1:
        summary.append("The key metrics are averages per match.")
    if n < 3:
        summary.append("With so few matches, the averages can change a lot with one more match.")

    xg, xg_against = average(own, "xg"), average(against, "xg")
    about_shots = [
        f"{opponent} takes {show(average(own, 'shots'))} shots per match, "
        f"{show(average(own, 'shots_on_target'))} of them on target."
    ]
    if xg is not None:
        about_shots.append(f"xG per match: {show(xg)} created, {show(xg_against)} conceded.")
    if any(row["xg"] is None for row in own + against):
        about_shots.append("Matches whose xG values are not complete are left out of the xG.")
    about_shots += [
        f"Danger in front of goal: {names[player_id]}, {show(round(total, 2))} xG in total."
        for player_id, total in scorers.most_common(3)
    ]

    notes = []
    ppda, ppda_against = average(own, "ppda"), average(against, "ppda")
    if None not in (ppda, ppda_against) and abs(ppda - ppda_against) >= 1:
        more = "more" if ppda < ppda_against else "less"
        notes.append(
            f"{opponent} presses {more} intensively than the teams it played: "
            f"PPDA {show(ppda)} against {show(ppda_against)}."
        )
    possession = average(own, "possession")
    if possession is not None and abs(possession - 50) >= 3:
        style = "keeps the ball" if possession > 50 else "leaves the ball to the other team"
        notes.append(f"{opponent} {style}: {show(possession, '%')} possession on average.")
    tilt = average(own, "field_tilt")
    if tilt is not None and abs(tilt - 50) >= 3:
        where = "in the attacking third" if tilt > 50 else "away from the attacking third"
        notes.append(f"It plays mostly {where}: field tilt {show(tilt, '%')}.")
    from_set_pieces = sum(s.situation in ("corner", "free_kick") for s in shots)
    if from_set_pieces:
        notes.append(f"{from_set_pieces} of its {len(shots)} shots came from set pieces.")

    return {
        "summary": summary,
        "columns": [opponent],
        "key_metrics": [
            {"id": i, "name": name, "unit": u, "values": [average(own, i)]}
            for i, name, u in METRICS
        ],
        "shots_and_xg": about_shots,
        "shots": _shot_rows(shots, 0),
        "tactical_observations": notes or ["No statistic stands out in these matches."],
    }


def side_in(match: Match, team_name: str) -> str | None:
    wanted = team_name.casefold()
    if match.home_team.casefold() == wanted:
        return "home"
    return "away" if match.away_team.casefold() == wanted else None
