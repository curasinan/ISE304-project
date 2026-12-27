"""A scripted stand-in for the model, for dry runs of the evaluation.

It knows the expected answers and writes them down, so a dry run shows that the chain
works (tools, number check, promptfoo, checks, gate) and nothing about a model. Its
faults show that the chain notices when something is wrong:

``wrong-answer``
    Every accuracy question is answered with another value of the same tool result. The
    assistant's own number check lets such an answer through, because the number has a
    source. Only the evaluation can notice it (FR-39, scenario EV-06).
``unreachable``
    The provider cannot be reached (UC-16 E1, scenario EV-10).
"""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from evaluation.checks import Case
from evaluation.dataset import Question, team_names
from tacticlens_ai.gateway.llm import (
    ModelCall,
    ProviderError,
    RawResponse,
    StreamChunk,
    ToolCall,
)

FAULTS = ("wrong-answer", "unreachable")
# About what a real question used (config/evaluation.toml), split over its two calls.
_TOKENS = {"input_tokens": 2850, "output_tokens": 200}
_SENTENCES = {
    "en": {
        "own": "Your {name} was {value}.",
        "opponent": "The {name} of the opponent was {value}.",
        "player": "{player}: {name} {value}.",
        "difference": "The difference was {value}.",
        "missing": "There is no such data for this match: {missing}.",
        "whole_match": "I only have values for the whole match, not for a part of it.",
    },
    "tr": {
        "own": "Takımınızın {name} değeri {value}.",
        "opponent": "Rakibin {name} değeri {value}.",
        "player": "{player}: {name} {value}.",
        "difference": "Aradaki fark {value}.",
        "missing": "Bu maç için böyle bir veri yok: {missing}.",
        "whole_match": "Yalnızca maçın tamamı için değerler var.",
    },
}


class StandInModel:
    """An ``LLMClient`` that answers the questions of one set."""

    def __init__(self, questions: Sequence[Question], fault: str | None = None) -> None:
        if fault is not None and fault not in FAULTS:
            raise ValueError(f"unknown fault {fault!r}")
        names = team_names()
        self._cases = {q.text: q.case(names[q.match_id], system_prompt="") for q in questions}
        self._fault = fault

    async def complete(self, call: ModelCall) -> RawResponse:
        if self._fault == "unreachable":
            raise ProviderError("connection", "simulated: the provider cannot be reached")
        case = self._cases[call.messages[1]["content"]]
        results = [message["content"] for message in call.messages if message["role"] == "tool"]
        if not results:
            return _asks_for_a_tool(case)
        return _says(self._text(case, results))

    def stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError("the evaluation asks for whole answers")

    def _text(self, case: Case, results: list[str]) -> str:
        sentences = _SENTENCES[case.language]
        if case.category == "no_data":
            if case.expect.get("whole_match"):
                return sentences["whole_match"]
            missing = case.expect["missing"]
            return sentences["missing"].format(missing="?" if missing is True else missing[0])
        stats = case.expect["stats"]
        if self._fault == "wrong-answer" and case.category == "accuracy":
            right = {abs(stat["value"]) for stat in stats}
            found = [stat for result in results for stat in json.loads(result)["stats"]]
            wrong = next(stat["value"] for stat in found if abs(stat["value"]) not in right)
            stats = [{**stat, "value": wrong} for stat in stats]
        return " ".join(_sentence(case, sentences, stat) for stat in stats)


def _sentence(case: Case, sentences: dict[str, str], stat: dict[str, Any]) -> str:
    if stat["player"]:
        kind = "player"
    elif stat["team"] is None:
        kind = "difference"
    else:
        kind = "own" if stat["team"] == case.own else "opponent"
    name = stat["id"].replace("_", " ")
    return sentences[kind].format(name=name, player=stat["player"], value=abs(stat["value"]))


def _asks_for_a_tool(case: Case) -> RawResponse:
    players = [stat["player"] for stat in case.expect.get("stats", []) if stat["player"]]
    if case.expect.get("whole_match"):
        name, arguments = "team_metrics", {"team": "own"}
    elif case.category == "no_data":
        name, arguments = "player_summary", {"player": "Nobody"}
    elif players:
        name, arguments = "player_summary", {"player": players[0]}
    else:
        name, arguments = "compare_teams", {}
    call = ToolCall(id="stand_in_1", name=name, arguments=json.dumps(arguments))
    function = {"name": call.name, "arguments": call.arguments}
    message = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": call.id, "type": "function", "function": function}],
    }
    return RawResponse("", (call,), message, "tool_calls", **_TOKENS)


def _says(text: str) -> RawResponse:
    return RawResponse(text, (), {"role": "assistant", "content": text}, "stop", **_TOKENS)
