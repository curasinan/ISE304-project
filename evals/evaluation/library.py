"""The matches the evaluation asks about: the sample data, seen by a team of its own.

Every evaluation run is recorded for the team and user ``evaluation``. Its spending is
therefore visible on its own in the usage records, has its own monthly limit, and counts
towards the limit of the whole system like any other team's. The team exists only here:
the real team list belongs to the backend (docs/contracts.md, section 2).
"""

import json
from importlib import resources
from typing import Any

from tacticlens_ai.auth.base import AuthContext, Membership
from tacticlens_ai.tools.fake import FakeMetricsProvider

TEAM = "evaluation"
EVALUATOR = AuthContext(
    user_id="evaluation", memberships=(Membership(team_id=TEAM, role="analyst"),)
)
_SAMPLE_TEAM = "t-01"


def sample_matches() -> list[dict[str, Any]]:
    """The sample matches of one team, handed over to the evaluation team."""
    file = resources.files("tacticlens_ai.tools").joinpath("fixtures/matches.json")
    matches = json.loads(file.read_text("utf-8"))["matches"]
    return [{**match, "team_id": TEAM} for match in matches if match["team_id"] == _SAMPLE_TEAM]


def sample_library() -> FakeMetricsProvider:
    return FakeMetricsProvider({"matches": sample_matches()})
