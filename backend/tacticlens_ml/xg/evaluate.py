"""Scores that decide whether an xG model is good enough to publish."""

from typing import Any

import numpy as np
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score

MAX_RATIO_ERROR = 0.15


def scores(goal: np.ndarray, xg: np.ndarray) -> dict[str, float]:
    return {
        "shots": len(goal),
        "goal_rate": float(np.mean(goal)),
        "mean_xg": float(np.mean(xg)),
        "xg_per_goal": float(np.sum(xg) / np.sum(goal)),
        "brier": float(brier_score_loss(goal, xg)),
        "log_loss": float(log_loss(goal, xg)),
        "auc": float(roc_auc_score(goal, xg)),
    }


def calibration_curve(goal: np.ndarray, xg: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    """Mean xG and goal rate in groups of equal size, with the standard error of the goal rate."""
    rows = []
    for part in np.array_split(np.argsort(xg, kind="stable"), bins):
        if len(part) == 0:
            continue
        rate = float(np.mean(goal[part]))
        rows.append(
            {
                "shots": len(part),
                "mean_xg": float(np.mean(xg[part])),
                "goal_rate": rate,
                "standard_error": float(np.sqrt(rate * (1 - rate) / len(part))),
            }
        )
    return rows


def brier_gain(
    goal: np.ndarray, xg: np.ndarray, other: np.ndarray, groups: np.ndarray, draws: int = 1000
) -> dict[str, float]:
    """How much lower the Brier score of `xg` is than that of `other`.

    The 95 % interval comes from resampling whole matches, because shots of one match are related.
    """
    gain = (other - goal) ** 2 - (xg - goal) ** 2
    _, group = np.unique(groups, return_inverse=True)
    totals, counts = np.bincount(group, gain), np.bincount(group)
    picks = np.random.default_rng(0).integers(0, len(totals), (draws, len(totals)))
    resampled = totals[picks].sum(axis=1) / counts[picks].sum(axis=1)
    low, high = np.quantile(resampled, [0.025, 0.975])
    return {"gain": float(gain.mean()), "low": float(low), "high": float(high)}


def acceptance(model: dict[str, float], baseline: dict[str, float]) -> dict[str, Any]:
    """The acceptance criteria of WBS-4.2 on one test set."""
    ratio_error = model["mean_xg"] / model["goal_rate"] - 1
    checks = {
        "brier_better_than_baseline": model["brier"] < baseline["brier"],
        "mean_xg_within_15_percent": abs(ratio_error) <= MAX_RATIO_ERROR,
    }
    return {"ratio_error": ratio_error, **checks, "passed": all(checks.values())}
