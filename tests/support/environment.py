"""Keeps provider credentials and endpoints out of the test process."""

from collections.abc import MutableMapping

PROVIDER_PREFIXES = ("ANTHROPIC_", "LANGFUSE_", "LITELLM_", "OLLAMA_", "OPENAI_")


def scrub_provider_environment(environ: MutableMapping[str, str]) -> None:
    """Remove every provider variable and pin LiteLLM to its bundled price table.

    Without ``LITELLM_LOCAL_MODEL_COST_MAP`` LiteLLM downloads its model table
    from GitHub when it is imported, which would make tests depend on the network.
    """
    for name in [name for name in environ if name.startswith(PROVIDER_PREFIXES)]:
        del environ[name]
    environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
