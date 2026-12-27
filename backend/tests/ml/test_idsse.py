import pytest

from tacticlens_ml.loaders import idsse
from tacticlens_ml.metrics import match_metrics
from tacticlens_ml.schema import EventType, SetPiece, ShotOutcome


def player(number, starting="true"):
    return (
        f'<Player PersonId="P{number}" ShirtNumber="{number}" FirstName="F" LastName="L" '
        f'Shortname="Player {number}" Starting="{starting}"/>'
    )


META = f"""<PutDataRequest><MatchInformation>
<General MatchId="M1" CompetitionName="Bundesliga" Season="2022/2023" Result="1:0" MatchDay="1"
 KickoffTime="2023-05-27T15:30:00.000+02:00"/>
<Environment PitchX="105.00" PitchY="68.00"/>
<Teams>
<Team TeamId="H" TeamName="Home" Role="home"><Players>{player(1)}{player(2)}{player(3, "false")}</Players>
<TrainerStaff><Trainer Shortname="T" Role="headcoach"/></TrainerStaff></Team>
<Team TeamId="A" TeamName="Away" Role="guest"><Players>{player(11)}{player(12)}</Players>
<TrainerStaff><Trainer Shortname="T" Role="headcoach"/></TrainerStaff></Team>
</Teams>
<OtherGameInformation TotalTimeFirstHalf="2700000" TotalTimeSecondHalf="2700000"/>
</MatchInformation></PutDataRequest>""".encode()


def xml(time, body, position=None, **more):
    places = {"Position": position, **{k.replace("_", "-"): v for k, v in more.items()}}
    attributes = " ".join(f'X-{k}="{v[0]}" Y-{k}="{v[1]}"' for k, v in places.items() if v)
    return f'<Event EventId="{time}" EventTime="2023-05-27T{time}+02:00" {attributes}>{body}</Event>'


def play(team, number, receiver=None, result="successfullyCompleted"):
    to = f'Recipient="P{receiver}"' if receiver else ""
    return f'<Play Team="{team}" Player="P{number}" {to} Evaluation="{result}"><Pass/></Play>'


def duel(result, winner_role="withBallControl", kind="ground"):
    return (
        f'<TacklingGame Winner="P2" WinnerTeam="H" Loser="P11" LoserTeam="A" WinnerRole="{winner_role}" '
        f'WinnerResult="{result}" Type="{kind}"/>'
    )


KICK_OFF_1 = f'<KickOff GameSection="firstHalf" TeamLeft="H" TeamRight="A">{play("H", 1, 2)}</KickOff>'
KICK_OFF_2 = f'<KickOff GameSection="secondHalf" TeamLeft="A" TeamRight="H">{play("A", 11, 12)}</KickOff>'
PENALTY = (
    '<Penalty Team="H"><ShotAtGoal Team="H" Player="P1" TypeOfShot="head" xG="0.77">'
    "<SuccessfulShot/></ShotAtGoal></Penalty>"
)
EVENTS = [
    xml("15:30:00.000", KICK_OFF_1, (52.5, 34)),
    xml("15:30:02.000", play("H", 2, result="unsuccessful"), (60, 30), Source_Position=(58, 31)),
    xml("15:31:00.000", duel("fouled"), (40, 20)),
    xml("15:31:00.500", '<Foul Fouler="P11" TeamFouler="A" Fouled="P2" TeamFouled="H"/>'),
    xml("15:32:00.000", duel("layoff"), (40, 20)),
    xml("15:32:10.000", duel("ballClaimed", "withoutBallControl"), (40, 20)),
    xml("15:32:20.000", duel("layoff", kind="air"), (40, 20)),
    xml("15:33:00.000", "<Delete/>", (1, 1)),
    xml("16:15:00.000", '<FinalWhistle GameSection="firstHalf"/>'),
    xml("16:30:00.000", KICK_OFF_2, (52.5, 34)),
    xml("16:40:00.000", '<Substitution Team="H" PlayerOut="P2" PlayerIn="P3"/>'),
    xml("16:50:00.000", '<Caution Team="A" Player="P12" CardColor="red"/>'),
    xml("17:00:00.000", PENALTY, (11.5, 34), PositionFromTracking=(11, 34)),
    xml("17:01:00.000", '<BallClaiming Type="InterceptedBall" Team="A" Player="P11"/>', (30, 60)),
    xml("17:15:00.000", '<FinalWhistle GameSection="secondHalf"/>'),
]


@pytest.fixture
def match():
    # The files are not in the order of play.
    return idsse.convert_match(f"<PutDataRequest>{''.join(reversed(EVENTS))}</PutDataRequest>".encode(), META)


def test_every_source_event_is_kept_in_the_order_of_play(match):
    assert match.source_event_count == len(match.events) == len(EVENTS)
    assert [e.event_id for e in match.events] == sorted(e.event_id for e in match.events)
    assert match.events[7].type is EventType.OTHER  # withdrawn by the provider
    assert "Bassek" in match.attribution


def test_passes(match):
    first, second = match.events[:2]
    assert (first.completed, first.set_piece, first.related_player_id) == (True, SetPiece.KICK_OFF, "P2")
    assert (first.end_x, first.end_y) == (58, 37)  # where the receiver got the ball
    assert (second.x, second.completed, second.end_x) == (60, False, None)


def test_duels_and_the_place_of_a_foul(match):
    fouled, foul, lost, won, air = match.events[2:7]
    assert fouled.type is EventType.OTHER
    assert (foul.type, foul.team_id, foul.x, foul.y) == (EventType.FOUL, "A", 65, 20)  # seen by the away team
    assert (lost.type, lost.team_id) == (EventType.CHALLENGE, "A")
    assert (won.type, won.team_id, won.x) == (EventType.TACKLE, "H", 40)
    assert air.type is EventType.AERIAL


def test_teams_change_ends(match):
    assert match.events[9].team_id == "A"
    shot = match.events[12]
    assert (shot.x, shot.y) == (94, 34)  # the tracking position, attacking to the right
    assert (shot.shot_outcome, shot.set_piece, shot.provider_xg) == (ShotOutcome.GOAL, SetPiece.PENALTY, 0.77)
    claim = match.events[13]
    assert (claim.type, claim.x, claim.seconds) == (EventType.INTERCEPTION, 30, 1860)


def test_minutes_and_score(match):
    metrics = match_metrics(match)
    assert [t.goals for t in metrics.teams] == [1, 0]
    assert {p.player_id: p.minutes for p in metrics.players} == {
        "P1": 90, "P2": 55, "P3": 35, "P11": 90, "P12": 65,
    }  # fmt: skip


def test_load(monkeypatch):
    events = f"<PutDataRequest>{''.join(EVENTS)}</PutDataRequest>".encode()
    monkeypatch.setattr(idsse, "fetch_bytes", lambda url: META if "matchinformation" in url else events)
    assert idsse.load("J03WMX").home.name == "Home"
