"""Tracking frames: units, point of view and clock."""

import io
from datetime import timedelta

import numpy as np
import pytest
from test_idsse import EVENTS, META
from test_metrica import HEADER, SHOTS

from tacticlens_ml.loaders import idsse, metrica
from tacticlens_ml.tracking import Tracking

NAN = float("nan")


def small(**changes) -> Tracking:
    fields = {
        "match_id": "1",
        "attribution": "test data",
        "player_ids": ("P1", "P2"),
        "period": np.array([1, 1, 2]),
        "seconds": np.array([0.0, 0.04, 0.0]),
        "ball": np.array([[50, 30], [NAN, NAN], [52.5, 34]]),
        "players": np.array([[[1, 2], [NAN, NAN]], [[1, 2], [3, 4]], [[1, 2], [3, 4]]], dtype=float),
    }
    return Tracking(**{**fields, **changes})


def test_frames_leave_out_unknown_positions():
    first, second, _ = small().frames()
    assert (first.period, first.seconds, first.ball_x, first.ball_y) == (1, 0, 50, 30)
    assert [p.player_id for p in first.positions] == ["P1"]
    assert (second.ball_x, second.ball_y) == (None, None)
    assert [(p.x, p.y) for p in second.positions] == [(1, 2), (3, 4)]
    assert len(list(small().frames(step=2))) == 2


def test_between_gives_one_sequence():
    assert len(small().between(1, 0.02, 5)) == 1
    assert len(small().between(2, 0, 5)) == 1
    assert len(small().between(3, 0, 5)) == 0


def test_arrays_must_fit():
    with pytest.raises(ValueError, match="different length"):
        small(seconds=np.array([0.0]))


# The events start at 10 s and 3000 s. Home attacks to the right first, see SHOTS.
EVENT_ROWS = (
    HEADER,
    "Away,PASS,,1,250,10,251,11,Player2,,0.5,0.5,0.4,0.5",
    *SHOTS,
    "Home,PASS,,2,75000,3000,75001,3001,Player1,,0.5,0.5,0.4,0.5",
    "Away,PASS,,2,75000,3000,75001,3001,Player2,,0.5,0.5,0.4,0.5",
)


def team_csv(side, player, *rows):
    names = f"Period,Frame,Time [s],{player},,Bench{side},,Ball,"
    return "\n".join((f",,,{side},,{side},,,", ",,,1,,2,,,", names, *rows)).encode()


HOME_CSV = team_csv(
    "Home",
    "Player1",
    "1,249,9.96,0.1,0.25,NaN,NaN,0.5,0.5",
    "1,250,10,0.1,0.25,NaN,NaN,0.5,0.5",
    "2,75000,3000,0.9,0.75,NaN,NaN,NaN,NaN",
)
AWAY_CSV = team_csv(
    "Away",
    "Player2",
    "1,249,9.96,0.9,0.25,NaN,NaN,0.5,0.5",
    "1,250,10,0.9,0.25,NaN,NaN,0.5,0.5",
    "2,75000,3000,0.1,1.05,NaN,NaN,NaN,NaN",
)


def fake_files(monkeypatch, home=HOME_CSV, away=AWAY_CSV):
    monkeypatch.setattr(metrica, "fetch_bytes", lambda url: "\n".join(EVENT_ROWS).encode())
    monkeypatch.setattr(metrica, "fetch_file", lambda url: io.BytesIO(home if "Home_Team" in url else away))


def test_metrica_csv(monkeypatch):
    fake_files(monkeypatch)
    tracking = metrica.load_tracking(1)
    assert tracking.player_ids == ("Player1", "Player2")  # the players on the bench are left out
    assert tracking.period.tolist() == [1, 2]  # the frame before the kick-off is left out
    assert tracking.seconds.tolist() == [0, 0]
    np.testing.assert_allclose(tracking.ball, [[52.5, 34], [NAN, NAN]])
    # Home is seen attacking to the right in both halves.
    np.testing.assert_allclose(tracking.players[:, 0], [[10.5, 17], [10.5, 17]])
    np.testing.assert_allclose(tracking.players[:, 1], [[94.5, 17], [94.5, -3.4]])  # may leave the pitch
    assert metrica.load(1).has_tracking


def test_metrica_files_of_two_teams_must_fit(monkeypatch):
    fake_files(monkeypatch, away=AWAY_CSV.replace(b"1,249,9.96", b"1,248,9.92"))
    with pytest.raises(ValueError, match="different frames"):
        metrica.load_tracking(1)
    with pytest.raises(LookupError):
        metrica.load_tracking(4)


def test_metrica_epts_columns_change_with_a_substitution(monkeypatch):
    class Name:
        def __init__(self, **fields):
            self.__dict__.update(fields)

    metadata = Name(
        frame_rate=25,
        teams=[Name(players=[Name(player_id="P1"), Name(player_id="P2")])],
        periods=[
            Name(id=1, end_timestamp=timedelta(seconds=0.04)),
            Name(id=2, end_timestamp=timedelta(seconds=0.08)),
        ],
    )
    rows = [
        {"frame_id": 1, "ball_x": 0.5, "ball_y": 0.4, "player_P1_x": 0.1, "player_P1_y": 0.2, "speed": 1},
        {"frame_id": 2, "ball_x": NAN, "ball_y": NAN, "player_P2_x": 0.3, "player_P2_y": 0.4},
    ]
    monkeypatch.setattr(metrica, "read_raw_data", lambda file, metadata: iter(rows))
    table = metrica.read_tracking_epts(io.BytesIO(), metadata)
    assert table["period"].tolist() == [1, 2]
    np.testing.assert_allclose(table["P1", "x"], [0.1, NAN])
    np.testing.assert_allclose(table["P2", "y"], [NAN, 0.4])


def frame_set(section, team, person, *frames):
    rows = "".join(f'<Frame N="{n}" T="2023-05-27T{t}+00:00" X="{x}" Y="{y}"/>' for n, t, x, y in frames)
    return f'<FrameSet GameSection="{section}" TeamId="{team}" PersonId="{person}">{rows}</FrameSet>'


# The first half starts at 13:30:00 UTC, the second at 14:30:00; H is on the left in the first half.
POSITIONS = [
    frame_set("firstHalf", "referee", "R", (9999, "13:29:59.960", 0, 0)),
    frame_set("firstHalf", "H", "P1", (9999, "13:29:59.960", 9, 9), (10000, "13:30:00.000", -42.5, 24)),
    frame_set("firstHalf", "A", "P11", (10001, "13:30:00.040", 40, -34)),
    frame_set("firstHalf", "BALL", "B", (10000, "13:30:00.000", 0, 0), (10001, "13:30:00.040", 1, 2)),
    frame_set("secondHalf", "H", "P1", (100000, "14:30:00.000", 42.5, -24)),
    frame_set("secondHalf", "BALL", "B", (100000, "14:30:00.000", 0, 0)),
]


def position_file(*sets):
    text = f"<PutDataRequest><Positions><MetaData/>{''.join(sets)}</Positions></PutDataRequest>"
    return io.BytesIO(text.encode())


def test_idsse(monkeypatch):
    events = f"<PutDataRequest>{''.join(EVENTS)}</PutDataRequest>".encode()
    monkeypatch.setattr(idsse, "fetch_bytes", lambda url: META if "matchinformation" in url else events)
    monkeypatch.setattr(idsse, "fetch_file", lambda url: position_file(*POSITIONS))
    tracking = idsse.load_tracking("J03WMX")
    assert tracking.player_ids == ("P1", "P11")
    assert tracking.period.tolist() == [1, 1, 2]
    np.testing.assert_allclose(tracking.seconds, [0, 0.04, 0], atol=1e-9)
    np.testing.assert_allclose(tracking.ball, [[52.5, 34], [53.5, 32], [52.5, 34]])
    np.testing.assert_allclose(tracking.players[:, 0], [[10, 10], [NAN, NAN], [10, 10]])
    np.testing.assert_allclose(tracking.players[:, 1], [[NAN, NAN], [92.5, 68], [NAN, NAN]])
    with pytest.raises(ValueError, match="no frames"):
        idsse.convert_tracking(position_file(), events, META)
