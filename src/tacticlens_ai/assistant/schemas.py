"""What a caller sends to the assistant and what it gets back."""

import unicodedata
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from tacticlens_ai.tools.schemas import Stat

_Id = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

# answered: the answer is built on tool results, and the number check passed.
# no_data:  the tools were asked and have no data; the answer says what is missing.
# refused:  no answer from tool results exists; the text is the fixed reply.
Status = Literal["answered", "no_data", "refused"]

# Shown instead of anything the model wrote. It states no number.
CANNOT_ANSWER = "I cannot answer this question from the statistics of this match."


def is_blank(text: str) -> bool:
    """Is there nothing to see: only spaces, line breaks, control and format characters?"""
    return all(unicodedata.category(char) in ("Cc", "Cf", "Zs", "Zl", "Zp") for char in text)


def _not_blank(text: str) -> str:
    if is_blank(text):
        raise ValueError("the question is empty")
    return text


class AskRequest(BaseModel):
    """Body of ``POST /assistant/ask``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    team_id: _Id  # the team the user asks for; it is charged for the question
    match_id: _Id
    # Its length is limited by the assistant configuration (HTTP 413), not here.
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1),
        AfterValidator(_not_blank),
    ]


class AssistantAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str  # the same ID as in the usage records of this question
    answer: str
    status: Status
    # Name, value and match of every statistic the answer is based on (FR-25).
    used_stats: list[Stat]
    used_tools: list[str]  # the tools that were run for this answer, each once
    model: str  # the model that wrote the answer, e.g. "claude-sonnet-5-6"
    fallback_used: bool  # True: the local model wrote it (UC-11 A1)


@dataclass(frozen=True)
class AssistantEvent:
    """One step of a question, for a caller that wants to show progress.

    ``tool``: a tool call of the model was handled (``found`` says whether it
    returned data). ``fallback``: the question starts again on the local model.
    ``answer``: the checked answer; always the last event. Text of the model is
    never an event before it has passed the number check.
    """

    type: Literal["tool", "fallback", "answer"]
    tool: str | None = None
    found: bool | None = None
    answer: AssistantAnswer | None = None
