"""Small hand-made matches for the tests."""

from itertools import count

from tacticlens_ml.metrics import MatchMetrics
from tacticlens_ml.schema import Event, EventType, Match, Player, ShotOutcome, Team

_ids = count()


def event(type_: EventType, team: str = "A", **fields) -> Event:
    base = {"event_id": str(next(_ids)), "period": 1, "seconds": 0.0, "player_id": f"{team}1"}
    return Event(type=type_, team_id=team, **{**base, **fields})


def a_pass(team: str = "A", x=50.0, y=34.0, end_x=None, end_y=None, completed=True, **fields) -> Event:
    return event(EventType.PASS, team, x=x, y=y, end_x=end_x, end_y=end_y, completed=completed, **fields)


def a_shot(team: str = "A", x=94.0, y=34.0, outcome=ShotOutcome.SAVED, **fields) -> Event:
    return event(EventType.SHOT, team, x=x, y=y, shot_outcome=outcome, **fields)


def a_match(*events: Event) -> Match:
    return Match(
        match_id="1",
        source="test",
        attribution="test data",
        home=Team(team_id="A", name="Team A"),
        away=Team(team_id="B", name="Team B"),
        players=[
            Player(player_id="A1", name="Ann", team_id="A", seconds_played=5400),
            Player(player_id="B1", name="Bea", team_id="B"),
        ],
        events=list(events),
        source_event_count=len(events),
    )


def assert_players_add_up(metrics: MatchMetrics) -> None:
    """FR-12: the values of the players add up to those of their team; own goals belong to no player."""
    for team in metrics.teams:
        players = [p for p in metrics.players if p.team_id == team.team_id]
        for name in ("passes", "passes_completed", "progressive_passes", "shots", "shots_on_target"):
            assert sum(getattr(p, name) for p in players) == getattr(team, name), (team.team_id, name)
        assert sum(p.goals for p in players) == team.goals - team.own_goals_for
        assert abs(sum(p.xg or 0 for p in players) - (team.xg or 0)) < 1e-9
