import numpy as np
import pandas as pd
import pytest
import sklearn
from builders import a_match, a_pass, a_shot

from tacticlens_ml.metrics import match_metrics
from tacticlens_ml.schema import BodyPart, SetPiece, ShotOutcome
from tacticlens_ml.xg import dataset, evaluate, train
from tacticlens_ml.xg import model as xg_model
from tacticlens_ml.xg.features import FEATURES, shot_features, situation


@pytest.fixture(scope="module")
def published():
    return xg_model.load_model()


def test_features():
    header = shot_features(a_shot(x=94, y=34, body_part=BodyPart.HEAD))
    assert header == (11, pytest.approx(0.6424, abs=1e-4), 1, 0, 0)
    assert shot_features(a_shot(set_piece=SetPiece.FREE_KICK))[4] == 1
    assert situation(a_shot(set_piece=SetPiece.PENALTY)) == "penalty"
    assert situation(a_shot(set_piece=SetPiece.CORNER)) == "free_kick"
    assert situation(a_shot(set_piece=SetPiece.THROW_IN)) == "open_play"


def test_shot_rows_leave_out_the_shootout_and_shots_without_a_place():
    rows, dropped = dataset.shot_rows(
        [a_shot(outcome=ShotOutcome.GOAL), a_shot(x=None, y=None), a_shot(period=5)], match_id=1
    )
    assert dropped == 1
    assert [(r["match_id"], r["goal"]) for r in rows] == [(1, True)]


def test_held_out_tournaments():
    table = pd.DataFrame(
        {"competition": ["FIFA World Cup", "FIFA World Cup", "UEFA Euro"], "season": ["2022", "2018", "2024"]}
    )
    assert list(dataset.is_held_out(table)) == [True, False, True]


# --- the published model -------------------------------------------------------------------------


def test_published_model_passed_its_tests(published):
    assert published.name == "gradient_boosting"
    assert published.info["passed"] is True


def test_xg_falls_with_distance_and_rises_with_the_angle(published):
    by_distance = published.predict([a_shot(x=x) for x in range(70, 104)])
    assert by_distance == sorted(by_distance)
    central, wide = published.predict([a_shot(x=97, y=34), a_shot(x=97, y=10)])
    assert central > wide
    assert all(0 < v < 1 for v in by_distance)


def test_xg_is_the_same_on_both_sides_of_the_pitch(published):
    left, right = published.predict([a_shot(x=95, y=28), a_shot(x=95, y=40)])
    assert left == pytest.approx(right)


def test_a_header_is_worth_less_than_a_foot(published):
    foot, header = published.predict([a_shot(x=97), a_shot(x=97, body_part=BodyPart.HEAD)])
    assert header < foot


def test_penalties_and_shots_without_a_place(published):
    penalty, nowhere = published.predict(
        [a_shot(x=None, y=None, set_piece=SetPiece.PENALTY), a_shot(x=None, y=None)]
    )
    assert penalty == published.penalty_xg == pytest.approx(0.77, abs=0.02)
    assert nowhere is None
    assert published.predict([]) == []


def test_every_shot_of_a_match_gets_its_xg():
    match = a_match(
        a_pass(), a_shot(), a_shot(x=80), a_shot("B"), a_shot(period=5, set_piece=SetPiece.PENALTY)
    )
    with_xg = xg_model.add_xg(match)
    shots = with_xg.events[1:]
    assert all(s.xg is not None for s in shots)
    assert match.events[1].xg is None  # the original match is not changed
    assert with_xg.events[0] == match.events[0]
    team = match_metrics(with_xg).teams[0]
    assert team.xg == pytest.approx(shots[0].xg + shots[1].xg)
    assert team.shots_without_xg == 0


def test_model_of_another_scikit_learn_version_is_refused(tmp_path, published):
    path = tmp_path / "old.joblib"
    xg_model.XgModel("old", None, 0.8, (0,), sklearn_version="0.1").save(path)
    with pytest.raises(RuntimeError, match=r"0\.1"):
        xg_model.load_model(path)
    assert published.sklearn_version == sklearn.__version__


# --- evaluation ----------------------------------------------------------------------------------


def test_scores_by_hand():
    s = evaluate.scores(np.array([1, 0, 0, 0]), np.array([0.5, 0.5, 0.1, 0.1]))
    assert s["brier"] == pytest.approx((0.25 + 0.25 + 0.01 + 0.01) / 4)
    assert (s["goal_rate"], s["mean_xg"]) == (0.25, pytest.approx(0.3))


@pytest.mark.parametrize(
    ("brier", "mean_xg", "passed"),
    [(0.07, 0.114, True), (0.07, 0.116, False), (0.07, 0.084, False), (0.08, 0.1, False)],
)
def test_acceptance(brier, mean_xg, passed):
    model = {"brier": brier, "mean_xg": mean_xg, "goal_rate": 0.1}
    assert evaluate.acceptance(model, {"brier": 0.08})["passed"] is passed


def test_calibration_curve_has_groups_of_equal_size():
    curve = evaluate.calibration_curve(np.array([0, 0, 1, 1]), np.array([0.1, 0.2, 0.8, 0.9]), bins=2)
    assert [(c["shots"], c["goal_rate"]) for c in curve] == [(2, 0), (2, 1)]


def test_brier_gain_is_positive_for_better_predictions():
    rng = np.random.default_rng(1)
    truth = rng.uniform(0, 0.6, 4000)
    goal = (rng.uniform(size=4000) < truth).astype(int)
    gain = evaluate.brier_gain(goal, truth, np.full(4000, goal.mean()), np.arange(4000) // 20)
    assert 0 < gain["low"] < gain["gain"] < gain["high"]


# --- training ------------------------------------------------------------------------------------


def synthetic_shots(size, seed, first_match=0, header_effect=2.0):
    """Shots whose true chance depends on distance and on the body part, which the baseline cannot see."""
    rng = np.random.default_rng(seed)
    shots = [
        a_shot(
            x=float(rng.uniform(80, 104)),
            y=float(rng.uniform(20, 48)),
            body_part=BodyPart.HEAD if rng.random() < 0.5 else BodyPart.FOOT,
            set_piece=SetPiece.PENALTY if i % 40 == 0 else None,
        )
        for i in range(size)
    ]
    rows, _ = dataset.shot_rows(shots, competition="Test", season="1", gender="male")
    table = pd.DataFrame(rows)
    logit = 1.5 - 0.2 * table["distance"] - header_effect * table["header"]
    chance = np.where(table["situation"] == "penalty", 0.8, 1 / (1 + np.exp(-logit)))
    table["goal"] = rng.random(size) < chance
    table["match_id"] = first_match + np.arange(size) // 25
    return table


@pytest.fixture(scope="module")
def quick_training():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(train, "SETTINGS", train.SETTINGS[:1])
        patch.setattr(train, "FOLDS", 3)
        yield


def test_training_publishes_a_model_that_passes(quick_training):
    test_set = synthetic_shots(6000, 2, first_match=1000)
    model, report = train.train(synthetic_shots(6000, 1), {"test": test_set})
    assert report["passed"] is True
    assert model.name == report["published"] == "gradient_boosting"
    assert model.columns == tuple(range(len(FEATURES)))
    assert 0.7 < model.penalty_xg < 0.9
    assert report["training"]["penalties"] == 150
    assert "statsbomb_xg" not in report["tests"]["test"]


def test_training_falls_back_to_the_baseline(quick_training):
    test_set = synthetic_shots(3000, 3, first_match=1000)
    test_set["goal"] = test_set["goal"] & (np.arange(3000) % 2 == 0)  # half as many goals as expected
    test_set["provider_xg"] = np.linspace(0.05, 0.15, 3000)
    model, report = train.train(synthetic_shots(3000, 1), {"test": test_set})
    assert report["passed"] is False
    assert model.name == "baseline"
    assert model.columns == (0, 1)
    assert model.predict([a_shot()])[0] > 0
    assert report["tests"]["test"]["statsbomb_xg"]["mean_xg"] == pytest.approx(0.1, abs=0.01)


def test_no_match_is_split_over_training_and_calibration():
    groups = np.repeat(np.arange(40), 5)

    class Spy:
        def fit(self, x, y):
            self.seen = set(x[:, 0])
            return self

        def predict_proba(self, x):
            assert not self.seen & set(x[:, 0])
            return np.tile([0.5, 0.5], (len(x), 1))

    x = groups[:, None].astype(float)
    assert (train.cross_validate(Spy(), None, x, groups % 2, groups) == 0.5).all()
