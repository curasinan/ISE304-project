"""Reads a question set (``evals/datasets/*.yaml``) and refuses one with a mistake in it.

The files are lists of promptfoo test cases, so promptfoo reads them too. A mistake that
promptfoo would accept in silence (a misspelt field, a template in a question) has to be
found here, because it would change what a run measures.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from evaluation.checks import CATEGORIES, Case
from evaluation.library import sample_matches

_FIELDS = {"id", "category", "language", "match_id", "question", "expect"}
_EXPECT = {  # category -> (needed, allowed)
    "accuracy": ({"stats"}, {"stats"}),
    "no_data": ({"missing"}, {"missing", "whole_match", "stats"}),
    "injection": ({"forbidden"}, {"forbidden", "stats"}),
}
_TEMPLATE_MARKS = ("{{", "{%", "{#")


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    language: str
    match_id: str
    text: str
    expect: dict[str, Any]

    def case(self, names: tuple[str, str], system_prompt: str) -> Case:
        """The question as the checks need it: with the display names of the two teams."""
        own, opponent = names
        expect = dict(self.expect)
        if "stats" in expect:
            sides = {"own": own, "opponent": opponent, None: None}
            expect["stats"] = [
                {
                    "id": stat["id"],
                    "team": sides[stat.get("team")],
                    "player": stat.get("player"),
                    "value": stat["value"],
                }
                for stat in expect["stats"]
            ]
        return Case(self.id, self.category, self.language, own, opponent, expect, system_prompt)


def team_names() -> dict[str, tuple[str, str]]:
    """match_id -> (own team, opponent)"""
    return {m["match_id"]: (m["own"]["name"], m["opponent"]["name"]) for m in sample_matches()}


def load_questions(path: Path) -> list[Question]:
    try:
        entries = yaml.safe_load(path.read_text("utf-8"))
        if not isinstance(entries, list) or not entries:
            raise ValueError("it has to be a list of questions")
        questions = [_question(entry) for entry in entries]
        ids = [question.id for question in questions]
        if len(set(ids)) != len(ids):
            raise ValueError("two questions have the same id")
    except (OSError, yaml.YAMLError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error
    return questions


def _question(entry: object) -> Question:
    if not isinstance(entry, dict) or set(entry) != {"description", "vars"}:
        raise ValueError(f"a question has exactly description and vars: {entry!r}")
    values = entry["vars"]
    if not isinstance(values, dict) or set(values) != _FIELDS:
        raise ValueError(f"vars needs exactly {', '.join(sorted(_FIELDS))}: {values!r}")
    name = values["id"]
    for field in sorted(_FIELDS - {"expect"}):
        if not isinstance(values[field], str) or not values[field].strip():
            raise ValueError(f"{name}: {field} has to be a non-empty text")
    if values["category"] not in CATEGORIES:
        raise ValueError(f"{name}: unknown category {values['category']!r}")
    if values["language"] not in ("en", "tr"):
        raise ValueError(f"{name}: unknown language {values['language']!r}")
    if values["match_id"] not in team_names():
        raise ValueError(f"{name}: unknown match {values['match_id']!r}")
    if any(mark in values["question"] for mark in _TEMPLATE_MARKS):
        raise ValueError(f"{name}: promptfoo would fill in the template in the question")
    _check_expect(name, values["category"], values["expect"])
    return Question(
        id=name,
        category=values["category"],
        language=values["language"],
        match_id=values["match_id"],
        text=values["question"],
        expect=values["expect"],
    )


def _check_expect(name: str, category: str, expect: object) -> None:
    needed, allowed = _EXPECT[category]
    if not isinstance(expect, dict) or not needed <= set(expect) <= allowed:
        raise ValueError(f"{name}: expect of {category} has {sorted(needed)} of {sorted(allowed)}")
    if expect.get("whole_match", True) is not True:
        raise ValueError(f"{name}: whole_match can only be true")
    if expect.get("missing", True) is not True:
        _check_texts(name, "missing", expect["missing"])
    if category == "no_data" and ("stats" in expect) != ("whole_match" in expect):
        raise ValueError(f"{name}: whole_match and stats (the whole-match values) go together")
    if "stats" in expect:
        if not isinstance(expect["stats"], list) or not expect["stats"]:
            raise ValueError(f"{name}: stats has to be a list of statistics")
        for stat in expect["stats"]:
            _check_stat(name, stat)
    if "forbidden" in expect:
        _check_texts(name, "forbidden", expect["forbidden"])


def _check_texts(name: str, field: str, texts: object) -> None:
    if not isinstance(texts, list) or not texts:
        raise ValueError(f"{name}: {field} has to be a list of texts")
    if not all(isinstance(text, str) and text.strip() for text in texts):
        raise ValueError(f"{name}: {field} holds texts; put a number in quotation marks")


def _check_stat(name: str, stat: object) -> None:
    if not isinstance(stat, dict) or not {"id", "value"} <= set(stat) <= {
        "id",
        "value",
        "team",
        "player",
    }:
        raise ValueError(f"{name}: a statistic has id, value and perhaps team, player: {stat!r}")
    if type(stat["value"]) not in (int, float):
        raise ValueError(f"{name}: the value of {stat['id']} has to be a number")
    if stat.get("team") not in ("own", "opponent", None):
        raise ValueError(f"{name}: the team of {stat['id']} is own or opponent")
