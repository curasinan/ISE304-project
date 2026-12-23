"""The tools as the model sees them, and the run of one tool call of the model.

The model sends only what the question decides (which team, which player). The
match and the team library come from the request and are filled in here, so a
model cannot read another match or another team's library, whatever a prompt or
a tool result tells it.
"""

import asyncio
import copy
import json
import logging
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from tacticlens_ai.auth.base import AuthContext
from tacticlens_ai.gateway.llm import ToolCall
from tacticlens_ai.tools.base import MetricsProvider, MetricsUnavailable
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    PlayerSummaryInput,
    ShotsInput,
    Stat,
    TeamMetricsInput,
    ToolInput,
    ToolOutput,
)

logger = logging.getLogger("tacticlens_ai.tools")

# Filled in from the request, never by the model.
SCOPE_FIELDS = ("match_id", "team_id")


@dataclass(frozen=True)
class Tool:
    name: str  # also the name of the provider method
    description: str
    input_model: type[ToolInput]


TOOLS: tuple[Tool, ...] = (
    Tool(
        "team_metrics",
        "Returns four statistics of one team for the whole match: possession (%), passing "
        "accuracy (%), PPDA (passes allowed per defensive action; a lower value means more "
        "intensive pressing) and field tilt (%, the share of passes in the attacking third). "
        "Use it for questions about ball control, passing, pressing or territory of one team. "
        "The values are for the whole match; there are no values per half or per minute.",
        TeamMetricsInput,
    ),
    Tool(
        "shots",
        "Returns the shot statistics of one team for the whole match: shots, shots on target, "
        "goals and xG (expected goals, the sum of the scoring probabilities of the shots). "
        "Use it for questions about chances, finishing or goals of one team. "
        "The values are for the whole match; there are no values per half or per minute.",
        ShotsInput,
    ),
    Tool(
        "player_summary",
        "Returns the statistics of one player for the whole match: minutes played, passes, "
        "progressive passes, shots, goals and xG. Use it for questions about one player. "
        "When no player or more than one player matches the name, the result says that "
        "there is no data; then tell the user so and do not guess.",
        PlayerSummaryInput,
    ),
    Tool(
        "compare_teams",
        "Returns the statistics of both teams of the match side by side, and for each "
        "statistic the difference (own team minus opponent): possession, passing accuracy, "
        "PPDA, field tilt, shots, shots on target, goals and xG. Use it whenever a question "
        "compares the two teams or asks how large a difference was; never calculate a "
        "difference yourself. It takes no arguments.",
        CompareTeamsInput,
    ),
)
_BY_NAME = {tool.name: tool for tool in TOOLS}


def _parameters(model: type[ToolInput]) -> dict[str, Any]:
    """The JSON Schema of the fields the model may send."""
    schema = model.model_json_schema()
    properties = {
        name: {key: value for key, value in field.items() if key != "title"}
        for name, field in schema.get("properties", {}).items()
        if name not in SCOPE_FIELDS
    }
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    required = [name for name in schema.get("required", []) if name not in SCOPE_FIELDS]
    if required:
        parameters["required"] = required
    return parameters


_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": _parameters(tool.input_model),
        },
    }
    for tool in TOOLS
]


def tool_definitions() -> list[dict[str, Any]]:
    """The tool set sent to the model, in the OpenAI chat format. Always the same."""
    return copy.deepcopy(_DEFINITIONS)


@dataclass(frozen=True)
class ToolRun:
    """What became of one tool call: the provider's output, or why it was not run."""

    call_id: str
    name: str
    output: ToolOutput | None = None
    error: str | None = None

    @property
    def ran(self) -> bool:
        return self.output is not None

    @property
    def content(self) -> str:
        """What the model gets back: one JSON document, so that every text in it is data."""
        if self.output is None:
            payload: dict[str, Any] = {"error": self.error}
        elif self.output.found:
            payload = {
                "found": True,
                # Without the match ID: the model cannot name a match and has no use for it.
                "stats": [
                    stat.model_dump(exclude_none=True, exclude={"match_id"})
                    for stat in self.output.stats
                ],
            }
        else:
            payload = {"found": False, "reason": self.output.reason}
        return json.dumps(payload, ensure_ascii=False)


def _problems(error: ValidationError, tool: Tool) -> str:
    """What to correct, without repeating anything the model sent."""
    allowed = [name for name in tool.input_model.model_fields if name not in SCOPE_FIELDS]
    problems: list[str] = []
    for problem in error.errors(include_input=False, include_url=False):
        field = problem["loc"][0] if problem["loc"] else ""
        if field in allowed:
            problems.append(f"{field}: {problem['msg']}")
        elif "an unknown field was sent" not in problems:
            problems.append("an unknown field was sent")
    fields = ", ".join(allowed) if allowed else "none"
    return f"The arguments do not fit the tool ({'; '.join(problems)}). Its fields: {fields}."


def cancel_requests() -> int:
    """How often the running task was asked to stop.

    A ``CancelledError`` that arrives while this number stays the same comes from the
    work the task waited for, not from the caller. Compared with its value before the
    work, not with zero: after a failed ``TaskGroup``, Python 3.12 does not count back.
    """
    task = asyncio.current_task()
    return task.cancelling() if task is not None else 0


def _checked(output: ToolOutput) -> ToolOutput:
    """The output, built again from its fields.

    Pydantic checks an object when it is created. A copy with changed fields
    (``model_copy``), an object made with ``model_construct`` or a subclass with more
    fields has not passed that check. Only what passes it here reaches the model.
    """
    return ToolOutput.model_validate(
        {
            "found": output.found,
            "reason": output.reason,
            "stats": [
                {name: getattr(stat, name) for name in Stat.model_fields} for stat in output.stats
            ],
        }
    )


async def run_tool(
    provider: MetricsProvider,
    call: ToolCall,
    *,
    match_id: str,
    team_id: str,
    ctx: AuthContext,
) -> ToolRun:
    """Check one tool call of the model and run it for the match and team of the request.

    A call that the schema does not allow is not run; the model gets an error
    result and can correct itself. A provider that fails raises
    ``MetricsUnavailable``: a failure is never turned into "no data".
    """

    def refused(reason: str) -> ToolRun:
        return ToolRun(call_id=call.id, name=call.name, error=reason)

    tool = _BY_NAME.get(call.name)
    if tool is None:
        return refused(f"There is no tool with that name. The tools are: {', '.join(_BY_NAME)}.")
    text = call.arguments.strip()
    try:
        raw = json.loads(text) if text else {}
    except (ValueError, RecursionError):  # RecursionError: thousands of nested brackets
        return refused("The arguments are not valid JSON. Send one JSON object.")
    if not isinstance(raw, dict):
        return refused("The arguments have to be one JSON object.")
    scoped = [name for name in SCOPE_FIELDS if name in raw]
    if scoped:
        return refused(
            f"Unknown field: {', '.join(scoped)}. The match and the team are set by the "
            "system and cannot be chosen."
        )
    try:
        args = tool.input_model.model_validate({**raw, "match_id": match_id, "team_id": team_id})
    except ValidationError as error:
        return refused(_problems(error, tool))

    requests = cancel_requests()
    try:
        output = await getattr(provider, tool.name)(args, ctx)
    except asyncio.CancelledError:
        if cancel_requests() > requests:
            raise
        logger.error("metrics provider cancelled its own work in %s", tool.name)
        raise MetricsUnavailable(tool.name) from None
    except Exception as error:
        # Only the kind of error: its text can carry details of the backend.
        logger.error("metrics provider failed in %s (%s)", tool.name, type(error).__name__)
        raise MetricsUnavailable(tool.name) from None
    if not isinstance(output, ToolOutput):
        logger.error("metrics provider returned no tool output in %s", tool.name)
        raise MetricsUnavailable(tool.name)
    try:
        output = _checked(output)
    except Exception as error:
        logger.error(
            "metrics provider returned an output that does not fit the schema in %s (%s)",
            tool.name,
            type(error).__name__,
        )
        raise MetricsUnavailable(tool.name) from None
    if any(stat.match_id != match_id for stat in output.stats):
        logger.error("metrics provider returned another match in %s", tool.name)
        raise MetricsUnavailable(tool.name)
    return ToolRun(call_id=call.id, name=call.name, output=output)
