"""Configuration of the assistant: its model, its limits and its system prompt."""

import hashlib
import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from tacticlens_ai.observability.events import PromptRef

# The name of the system prompt in traces and in the prompt management of Langfuse.
PROMPT_NAME = "assistant-system"

_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AssistantConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Alias of the model that answers questions (gateway configuration). The model that
    # answers when this one cannot is named there too.
    model: _Name = "primary"
    # Model calls for one question on one model: tool rounds, the answer and one second
    # try of the answer. The quota estimate of one question covers three (models.toml).
    max_model_calls: int = Field(default=3, ge=2, le=3)
    max_tool_calls_per_step: int = Field(default=8, ge=1, le=32)
    # How long the metrics provider may take for the tools of one step, and for the
    # question whether the match may be read. A question can take this up to five times, on
    # top of its model calls; ``reservation_ttl_seconds`` of the quota has to be longer.
    tool_timeout_seconds: float = Field(default=10.0, gt=0, le=60, allow_inf_nan=False)
    max_question_chars: int = Field(default=2000, ge=1, le=10_000)
    max_body_bytes: int = Field(default=16_384, ge=1, le=1_048_576)  # of the HTTP request body
    # Roles of a team membership that may ask (UC-11: coach and analyst).
    allowed_roles: tuple[_Name, ...] = Field(default=("coach", "analyst"), min_length=1)
    # The same text for every question: nothing is filled in per request.
    system_prompt: _Name

    @property
    def prompt_version(self) -> str:
        """Changes whenever the prompt text changes; written to the log with every question."""
        return hashlib.sha256(self.system_prompt.encode("utf-8")).hexdigest()[:12]

    @property
    def prompt(self) -> PromptRef:
        return PromptRef(name=PROMPT_NAME, version=self.prompt_version)


def load_assistant_config(path: Path) -> AssistantConfig:
    """Read the configuration file and the prompt file it names (relative to itself)."""
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"{path}: the file cannot be read ({type(error).__name__}).") from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"{path}: not valid TOML ({error}).") from error
    if "system_prompt" in values:
        raise ValueError(
            f"{path}: system_prompt is not a setting. The prompt is a file of its own, named "
            "by system_prompt_file."
        )
    prompt_file = values.pop("system_prompt_file", None)
    if not isinstance(prompt_file, str) or not prompt_file:
        raise ValueError(f"{path}: system_prompt_file is missing.")
    try:
        prompt = (path.parent / prompt_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(
            f"{path}: the prompt file {prompt_file} cannot be read ({type(error).__name__})."
        ) from error
    if not prompt.strip():
        raise ValueError(f"{path}: the prompt file {prompt_file} is empty.")
    try:
        return AssistantConfig(**values, system_prompt=prompt)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            for problem in error.errors(include_input=False, include_url=False)
        )
        raise ValueError(f"{path}: {problems}") from error
