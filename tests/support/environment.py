"""Keeps provider credentials and endpoints out of the test process."""

from collections.abc import MutableMapping

PROVIDER_PREFIXES = ("ANTHROPIC_", "LANGFUSE_", "LITELLM_", "OLLAMA_", "OPENAI_")

GUARD_SETTINGS = {
    # LiteLLM uses the price table bundled with the package instead of downloading one.
    "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    # LiteLLM fetches none of its other remote files (beta header list, tokenizers).
    "LITELLM_OFFLINE_MODE": "true",
    # In its default "DEV" mode LiteLLM loads the nearest .env file when it is imported,
    # which would put the developer's real key back into the test process.
    "LITELLM_MODE": "PRODUCTION",
    # python-dotenv's load_dotenv() does nothing, whoever calls it. This does not cover
    # dotenv_values() or the env_file setting of pydantic-settings: they still read .env.
    "PYTHON_DOTENV_DISABLED": "1",
}


def scrub_provider_environment(environ: MutableMapping[str, str]) -> None:
    """Remove the variables that carry a provider prefix, then apply GUARD_SETTINGS."""
    for name in [name for name in environ if name.startswith(PROVIDER_PREFIXES)]:
        del environ[name]
    environ.update(GUARD_SETTINGS)
