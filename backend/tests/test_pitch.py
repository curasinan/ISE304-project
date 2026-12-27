import math

import pytest

from tacticlens_ml.loaders import statsbomb, wyscout
from tacticlens_ml.pitch import clip, flip, from_marks, goal_angle, goal_distance


def test_statsbomb_markings_land_on_the_real_markings():
    def point(x, y):
        return from_marks(x, y, statsbomb._MARKS_X, statsbomb._MARKS_Y)

    assert point(108, 40) == (94.0, 34.0)  # penalty spot, 11 m from the goal
    assert point(120, 36) == (105.0, pytest.approx(30.34))  # goal post
    assert point(60, 40) == (52.5, 34.0)
    assert point(102, 18) == (88.5, pytest.approx(13.84))  # corner of the penalty area


def test_wyscout_penalty_spot():
    assert from_marks(90, 50, wyscout._MARKS_X, wyscout._MARKS_Y) == (94.0, 34.0)


def test_points_outside_the_pitch_move_to_its_edge():
    assert from_marks(120.9, -1, statsbomb._MARKS_X, statsbomb._MARKS_Y) == (105.0, 0.0)
    assert clip(-2, 70) == (0.0, 68.0)


def test_flip_is_its_own_inverse():
    assert flip(*flip(20, 10)) == (20, 10)
    assert flip(0, 0) == (105, 68)


def test_goal_distance_and_angle():
    assert goal_distance(94, 34) == 11
    assert goal_distance(102, 30) == 5
    assert goal_angle(94, 34) == pytest.approx(2 * math.atan(3.66 / 11))
    assert goal_angle(105, 34) == pytest.approx(math.pi)  # between the posts
    assert goal_angle(105, 10) == pytest.approx(0)  # on the goal line, beside the goal
    assert goal_angle(95, 20) == pytest.approx(goal_angle(95, 48))
