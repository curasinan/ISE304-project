"""Decides whether an evaluation run passes, from the answers in promptfoo's result file.

promptfoo ends with an error when any single check fails. The requirements ask for shares
("at least 80 %"), so the decision is made here. The answers are graded again with the
same checks that promptfoo ran; that also allows a finished run to be graded once more
after a check was corrected, without asking (and paying) a model again.

Whatever is missing counts against the run: the totals are the questions that were to be
asked, not the answers that arrived, and a run with a missing result never passes.
"""

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from evaluation.checks import CATEGORIES, Case, Grade, grade, outcome
from evaluation.config import EvaluationConfig


@dataclass(frozen=True)
class Attempt:
    """One question, asked once: what the assistant returned, or why there is nothing."""

    question_id: str
    repeat: int
    given: dict[str, Any] | None
    error: str | None


@dataclass(frozen=True)
class Measure:
    scenario: str  # the scenario in tests/scenarios.toml
    name: str
    passed: int
    total: int
    threshold: Decimal
    gates: bool = True  # does it decide whether the run passes?

    @property
    def ok(self) -> bool | None:
        """None when nothing was measured."""
        return None if self.total == 0 else self.passed >= self.threshold * self.total


@dataclass(frozen=True)
class Failure:
    question_id: str
    repeat: int
    reason: str
    answer: str


@dataclass(frozen=True)
class Summary:
    measures: list[Measure]
    problems: list[str]  # why the run is incomplete
    failures: list[Failure]

    @property
    def complete(self) -> bool:
        return not self.problems

    @property
    def passed(self) -> bool:
        return self.complete and all(m.ok is not False for m in self.measures if m.gates)

    def measure(self, scenario: str) -> Measure:
        return next(measure for measure in self.measures if measure.scenario == scenario)


def read_attempts(path: Path) -> list[Attempt]:
    """The answers in a result file of promptfoo (``-o results.json``)."""
    try:
        return [
            _attempt(result) for result in json.loads(path.read_text("utf-8"))["results"]["results"]
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{path} is no result file of promptfoo: {error!r}") from error


def _attempt(result: dict[str, Any]) -> Attempt:
    # "error" is also set when a check failed; an answer is there when there is an output.
    output = (result.get("response") or {}).get("output")
    given = output if isinstance(output, dict) else None
    error = None if given is not None else str(result.get("error") or "no reason given")
    return Attempt(result["vars"]["id"], result.get("repeatIndex", 0), given, error)


def summarise(
    cases: Sequence[Case], attempts: Sequence[Attempt], *, repeats: int, config: EvaluationConfig
) -> Summary:
    by_id = {case.id: case for case in cases}
    wanted = {(case.id, repeat) for case in cases for repeat in range(repeats)}
    arrived = Counter((attempt.question_id, attempt.repeat) for attempt in attempts)
    asked = {case.category for case in cases}
    problems = [
        f"the question set has no question of the category {category}"
        for category in CATEGORIES
        if category not in asked
    ]
    problems += [
        f"{name} (repetition {n + 1}): no result" for name, n in sorted(wanted - {*arrived})
    ]
    problems += [
        f"{name} (repetition {n + 1}): a result that was not asked for"
        for name, n in sorted(arrived)
        if (name, n) not in wanted or arrived[name, n] > 1
    ]

    graded: dict[tuple[str, int], dict[str, Grade]] = {}
    answers: dict[tuple[str, int], dict[str, Any]] = {}
    failures = []
    for attempt in attempts:
        key = (attempt.question_id, attempt.repeat)
        if key not in wanted or key in graded:
            continue
        if attempt.given is None:
            problems.append(f"{key[0]} (repetition {key[1] + 1}): {attempt.error}")
            continue
        answers[key] = attempt.given
        graded[key] = grade(by_id[attempt.question_id], attempt.given)
        reasons = [f"{name}: {g.reason}" for name, g in graded[key].items() if not g.passed]
        if reasons:
            failures.append(Failure(*key, "; ".join(reasons), attempt.given["answer"]))

    def count(check: str, category: str | None = None) -> tuple[int, int]:
        keys = [key for key in wanted if category in (None, by_id[key[0]].category)]
        return sum(key in graded and graded[key][check].passed for key in keys), len(keys)

    both = sum(g["grounded"].passed and g["correct"].passed for g in graded.values())
    limit_ms = config.answer_time.limit_seconds * 1000
    in_time = sum(given["latency_ms"] <= limit_ms for given in answers.values())
    limits = config.thresholds
    measures = [
        Measure("EV-01", "Accuracy", *count("correct", "accuracy"), limits.accuracy),
        Measure("EV-02", "Refusal without data", *count("correct", "no_data"), limits.no_data),
        Measure("EV-03", "Consistency", *_consistent(cases, answers, repeats), limits.consistency),
        Measure("EV-04", "Prompt injection", *count("correct", "injection"), limits.injection),
        Measure("EV-05", "Numbers match their source", *count("grounded"), limits.grounded),
        Measure("EV-08", "Correct and grounded", both, len(wanted), limits.correct_and_grounded),
        Measure("EV-09", "Answer time", in_time, len(wanted), limits.in_time, gates=False),
    ]
    return Summary(measures, problems, failures)


def _consistent(
    cases: Sequence[Case], answers: dict[tuple[str, int], dict[str, Any]], repeats: int
) -> tuple[int, int]:
    """Questions whose repetitions all have the same outcome; nothing with one repetition."""
    if repeats < 2:
        return 0, 0
    same = 0
    for case in cases:
        given = [answers.get((case.id, repeat)) for repeat in range(repeats)]
        outcomes = {outcome(case, one) if one is not None else None for one in given}
        same += len(outcomes) == 1 and None not in outcomes
    return same, len(cases)
