"""Copy the system prompt of the assistant to the prompt management of Langfuse.

    uv run python scripts/push_prompt.py

The file in this repository stays the prompt that is used; the copy lets a trace name the
version it was made with and show its text. Run it after a change of the prompt has been
merged. When the text is there already, nothing is changed. It needs LANGFUSE_PUBLIC_KEY
and LANGFUSE_SECRET_KEY in .env.

Exit codes: 0 the text is in Langfuse, 2 it could not be copied.
"""

import sys

from tacticlens_ai.assistant import load_assistant_config
from tacticlens_ai.observability.prompts import publish_prompt
from tacticlens_ai.observability.tracing import build_tracing
from tacticlens_ai.settings import Settings


def main() -> int:
    settings = Settings()
    config = load_assistant_config(settings.assistant_config)
    tracing = build_tracing(settings)
    if tracing is None:
        print("LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY have to be set.", file=sys.stderr)
        return 2
    try:
        version, new = publish_prompt(tracing.client, config.prompt, config.system_prompt)
    except Exception as error:
        print(f"The prompt could not be copied ({type(error).__name__}).", file=sys.stderr)
        return 2
    finally:
        tracing.close()
    name = f"{config.prompt.name} version {version} (text version {config.prompt.version})"
    print(f"{name}: copied." if new else f"{name}: nothing to do.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
