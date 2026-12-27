"""The published xG model and how it gives every shot of a match its xG."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn

from ..schema import Event, EventType, Match
from .features import feature_matrix, situation

MODEL_PATH = Path(__file__).with_name("xg_model.joblib")


@dataclass
class XgModel:
    """A calibrated classifier for shots from play and free kicks, and one fixed value for penalties.

    All penalties have the same distance, angle and body part, so the model has nothing to learn from
    them; `penalty_xg` is the share of penalties scored in the training data.
    """

    name: str  # "gradient_boosting", or "baseline" when the main model missed its targets
    classifier: Any
    penalty_xg: float
    columns: tuple[int, ...]
    info: dict[str, Any] = field(default_factory=dict)
    sklearn_version: str = sklearn.__version__

    def predict_features(self, features: np.ndarray) -> np.ndarray:
        return self.classifier.predict_proba(features[:, self.columns])[:, 1]

    def predict(self, shots: Sequence[Event]) -> list[float | None]:
        """xG per shot; None for a shot without coordinates that is not a penalty."""
        xg: list[float | None] = [self.penalty_xg if situation(s) == "penalty" else None for s in shots]
        todo = [i for i, s in enumerate(shots) if xg[i] is None and s.x is not None and s.y is not None]
        if todo:
            values = self.predict_features(feature_matrix(shots[i] for i in todo))
            for i, value in zip(todo, values, strict=True):
                xg[i] = float(value)
        return xg

    def save(self, path: Path = MODEL_PATH) -> None:
        joblib.dump(self, path, compress=3)


@lru_cache(maxsize=1)
def load_model(path: Path = MODEL_PATH) -> XgModel:
    """Load the published model. The file is code: never point this at a file from a user."""
    model = joblib.load(path)
    if model.sklearn_version != sklearn.__version__:
        raise RuntimeError(
            f"the xG model was written with scikit-learn {model.sklearn_version}, "
            f"this environment has {sklearn.__version__}: install the pinned version or train again"
        )
    return model


def add_xg(match: Match, model: XgModel | None = None) -> Match:
    """Return a copy of the match in which every shot has the xG of the model."""
    model = model or load_model()
    shots = [e for e in match.events if e.type is EventType.SHOT]
    values = dict(zip((id(s) for s in shots), model.predict(shots), strict=True))
    events = [e.model_copy(update={"xg": values[id(e)]}) if id(e) in values else e for e in match.events]
    return match.model_copy(update={"events": events})
