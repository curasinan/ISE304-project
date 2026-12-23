"""System prompts in the prompt management of Langfuse.

The prompt that the assistant uses is always the file in this repository: a change is
reviewed and evaluated like code (FR-38, FR-39). Langfuse gets a copy, so that a trace can
name the version of the prompt and show its text. Nothing is ever read back from there to
be sent to a model.

The link between the two is a label made from the text: ``text-<version>``, where the
version is ``AssistantConfig.prompt_version``. So a service finds the copy of exactly its
own prompt, whichever version is the newest.
"""

import logging
from typing import TYPE_CHECKING

from tacticlens_ai.observability.events import PromptRef

if TYPE_CHECKING:
    from langfuse import Langfuse
    from langfuse.model import TextPromptClient

logger = logging.getLogger("tacticlens_ai.observability")


def label_of(prompt: PromptRef) -> str:
    return f"text-{prompt.version}"


def find_prompt(client: "Langfuse", prompt: PromptRef, text: str) -> "TextPromptClient | None":
    """The copy of this text in Langfuse, or None when there is none.

    Raises what the SDK raises when Langfuse does not answer or refuses the keys.
    """
    from langfuse.api import NotFoundError

    try:
        found = client.get_prompt(
            prompt.name, label=label_of(prompt), type="text", cache_ttl_seconds=0, max_retries=0
        )
    except NotFoundError:
        return None
    if found.prompt != text:
        logger.warning(
            "prompt %s version %d has the label %s in Langfuse, but another text",
            prompt.name,
            found.version,
            label_of(prompt),
        )
        return None
    return found


def publish_prompt(client: "Langfuse", prompt: PromptRef, text: str) -> tuple[int, bool]:
    """Copy a prompt to Langfuse unless this text is there. Returns its version, and if it is new.

    The new version gets the label "production": it is the one in the repository.
    """
    found = find_prompt(client, prompt, text)
    if found is not None:
        return found.version, False
    created = client.create_prompt(
        name=prompt.name,
        prompt=text,
        type="text",
        labels=[label_of(prompt), "production"],
        commit_message=f"text version {prompt.version} of the repository",
    )
    return created.version, True
