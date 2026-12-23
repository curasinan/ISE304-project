"""System prompts in the prompt management of Langfuse.

The prompt that the assistant uses is always the file in this repository: a change is
reviewed and evaluated like code (FR-38, FR-39). Langfuse gets a copy, so that a trace can
name the version of the prompt and show its text. Nothing is ever read back from there to
be sent to a model.

The link between the two is a label made from the text: ``text-<version>``, where the
version is ``AssistantConfig.prompt_version``. So a service finds the copy of exactly its
own prompt, whichever version is the newest.
"""

from typing import TYPE_CHECKING

from tacticlens_ai.observability.events import PromptRef

if TYPE_CHECKING:
    from langfuse import Langfuse
    from langfuse.model import TextPromptClient

_PRODUCTION = "production"


def label_of(prompt: PromptRef) -> str:
    return f"text-{prompt.version}"


def find_prompt(client: "Langfuse", prompt: PromptRef, text: str) -> "TextPromptClient | None":
    """The copy of this text in Langfuse, or None when there is none (or it was edited there).

    Raises what the SDK raises when Langfuse does not answer or refuses the keys.
    """
    from langfuse.api import NotFoundError
    from langfuse.model import TextPromptClient

    # Not ``client.get_prompt``: it logs a warning of its own for every prompt that is not
    # there, and the service looks again every minute.
    try:
        found = client.api.prompts.get(
            prompt.name, label=label_of(prompt), request_options={"max_retries": 0}
        )
    except NotFoundError:
        return None
    return TextPromptClient(found) if found.type == "text" and found.prompt == text else None


def publish_prompt(client: "Langfuse", prompt: PromptRef, text: str) -> tuple[int, str]:
    """Copy a prompt to Langfuse unless this text is there. Returns its version and what was done.

    Afterwards this version has the label "production": it is the one in the repository. A
    text that was there before gets the label back.
    """
    found = find_prompt(client, prompt, text)
    if found is not None:
        if _PRODUCTION in found.labels:
            return found.version, "nothing to do"
        client.update_prompt(name=prompt.name, version=found.version, new_labels=[_PRODUCTION])
        return found.version, "in production again"
    created = client.create_prompt(
        name=prompt.name,
        prompt=text,
        type="text",
        labels=[label_of(prompt), _PRODUCTION],
        commit_message=f"text version {prompt.version} of the repository",
    )
    return created.version, "copied"
