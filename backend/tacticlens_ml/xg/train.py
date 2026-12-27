"""Train the xG model, test it on shots it has never seen, and publish it only if it passes.

    python -m tacticlens_ml.xg.train

Every choice (settings, calibration method) is made with grouped cross-validation on the training
matches. The held-out tournaments and the external dataset are scored once, with the final model.
"""

import argparse
import json
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .dataset import is_held_out, statsbomb_shots, wyscout_shots
from .evaluate import acceptance, brier_gain, calibration_curve, scores
from .features import BASELINE_FEATURES, FEATURES
from .model import MODEL_PATH, XgModel

FOLDS = 5
SETTINGS = [
    {"max_leaf_nodes": leaves, "min_samples_leaf": samples}
    for leaves, samples in product((6, 12, 24), (100, 400))
]
CALIBRATIONS = ("sigmoid", "isotonic")  # sigmoid is Platt scaling
ALL_FEATURES = tuple(range(len(FEATURES)))
# More distance never raises xG and a wider view of the goal never lowers it.
_MONOTONIC = [-1, 1, 0, 0, 0]


def boosting(**settings: Any) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        learning_rate=0.05, max_iter=150, monotonic_cst=_MONOTONIC, random_state=0, **settings
    )


def baseline() -> Any:
    return make_pipeline(StandardScaler(), LogisticRegression())


def fit_calibrated(
    estimator: Any, method: str, x: np.ndarray, y: np.ndarray, groups: np.ndarray
) -> CalibratedClassifierCV:
    """Fit with calibration on matches that the calibrated classifier was not trained on."""
    splits = list(GroupKFold(FOLDS).split(x, y, groups))
    return CalibratedClassifierCV(estimator, method=method, cv=splits).fit(x, y)


def cross_validate(
    estimator: Any, method: str | None, x: np.ndarray, y: np.ndarray, groups: np.ndarray
) -> np.ndarray:
    """Out-of-fold predictions; no match is in both the training and the test part of a fold."""
    predictions = np.empty(len(y))
    for train, test in GroupKFold(FOLDS).split(x, y, groups):
        if method is None:
            fitted = estimator.fit(x[train], y[train])
        else:
            fitted = fit_calibrated(estimator, method, x[train], y[train], groups[train])
        predictions[test] = fitted.predict_proba(x[test])[:, 1]
    return predictions


def arrays(table: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return (
        table[list(FEATURES)].to_numpy(float),
        table["goal"].to_numpy(int),
        table["match_id"].to_numpy(),
    )


def choose(x: np.ndarray, y: np.ndarray, groups: np.ndarray) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compare settings and calibration methods by out-of-fold Brier score."""
    trials = []
    for settings, method in product(SETTINGS, CALIBRATIONS):
        predictions = cross_validate(boosting(**settings), method, x, y, groups)
        trials.append({"settings": settings, "calibration": method, **scores(y, predictions)})
    return min(trials, key=lambda t: t["brier"]), trials


def score_test_set(table: pd.DataFrame, model: XgModel, fallback: XgModel) -> dict[str, Any]:
    """Compare model and baseline on the shots of one test set (penalties are reported apart)."""
    penalties = table[table["situation"] == "penalty"]
    table = table[table["situation"] != "penalty"]
    x, y, groups = arrays(table)
    xg, base = model.predict_features(x), fallback.predict_features(x)
    report = {
        "matches": len(np.unique(groups)),
        "model": scores(y, xg),
        "baseline": scores(y, base),
        "brier_gain_over_baseline": brier_gain(y, xg, base, groups),
        "calibration": calibration_curve(y, xg),
        "baseline_calibration": calibration_curve(y, base),
        "penalties": {"shots": len(penalties), "goal_rate": float(penalties["goal"].mean())},
        "by_group": {
            f"{column}={value}": scores(y[mask], xg[mask])
            for column in ("competition", "body_part", "situation")
            for value in sorted(table[column].dropna().unique())
            if (mask := (table[column] == value).to_numpy()).sum() >= 50 and 0 < y[mask].sum() < mask.sum()
        },
    }
    if table["provider_xg"].notna().all():
        provider = table["provider_xg"].to_numpy(float)
        report["statsbomb_xg"] = scores(y, provider)
        report["statsbomb_calibration"] = calibration_curve(y, provider)
        report["correlation_with_statsbomb_xg"] = float(np.corrcoef(xg, provider)[0, 1])
    report["acceptance"] = acceptance(report["model"], report["baseline"])
    return report


def train(shots: pd.DataFrame, tests: dict[str, pd.DataFrame]) -> tuple[XgModel, dict[str, Any]]:
    """Return the model to publish and the report. The baseline is returned when the model fails a test."""
    is_penalty = shots["situation"] == "penalty"
    penalty_xg = float(shots.loc[is_penalty, "goal"].mean())
    x, y, groups = arrays(shots[~is_penalty])

    best, trials = choose(x, y, groups)
    x_base = x[:, BASELINE_FEATURES]
    base_oof = {m: scores(y, cross_validate(baseline(), m, x_base, y, groups)) for m in (None, *CALIBRATIONS)}
    base_method = min(CALIBRATIONS, key=lambda m: base_oof[m]["brier"])

    model = XgModel(
        "gradient_boosting",
        fit_calibrated(boosting(**best["settings"]), best["calibration"], x, y, groups),
        penalty_xg,
        ALL_FEATURES,
    )
    plain = XgModel("logistic", baseline().fit(x_base, y), penalty_xg, BASELINE_FEATURES)
    fallback = XgModel(
        "baseline", fit_calibrated(baseline(), base_method, x_base, y, groups), penalty_xg, BASELINE_FEATURES
    )
    report = {
        "training": {
            "matches": len(np.unique(groups)),
            "shots": len(y),
            "goals": int(y.sum()),
            "penalties": int(is_penalty.sum()),
            "penalty_xg": penalty_xg,
        },
        "chosen": {k: best[k] for k in ("settings", "calibration")},
        "cross_validation": {
            "model": best,
            "baseline": base_oof[None],
            f"baseline_{base_method}": base_oof[base_method],
            "trials": trials,
        },
        "tests": {name: score_test_set(table, model, plain) for name, table in tests.items()},
    }
    passed = all(t["acceptance"]["passed"] for t in report["tests"].values())
    published = model if passed else fallback
    report["passed"], report["published"] = passed, published.name
    published.info = {k: report[k] for k in ("training", "chosen", "passed", "published")}
    return published, report


def main() -> None:  # pragma: no cover - needs all open data; the parts are tested
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=Path("reports/xg_report.json"))
    args = parser.parse_args()

    shots, external = statsbomb_shots(), wyscout_shots()
    held_out = is_held_out(shots)
    model, report = train(
        shots[~held_out].reset_index(drop=True),
        {
            "held_out_tournaments": shots[held_out].reset_index(drop=True),
            "external_wyscout": external,
        },
    )
    report["dropped_without_coordinates"] = {
        "statsbomb": shots.attrs["dropped"],
        "wyscout": external.attrs["dropped"],
    }
    model.save(MODEL_PATH)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=1))
    print(json.dumps({"passed": report["passed"], "published": report["published"]}))


if __name__ == "__main__":
    main()
