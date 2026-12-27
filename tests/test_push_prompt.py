"""scripts/push_prompt.py: copies the system prompt of the repository to Langfuse."""

from pathlib import Path

import pytest

import push_prompt
from support.langfuse_stand_in import PromptServer, keys, without_network
from tacticlens_ai.assistant import load_assistant_config

ROOT = Path(__file__).parents[1]
CONFIG = ROOT / "config/assistant.toml"


def run(monkeypatch: pytest.MonkeyPatch, prompts: PromptServer, **changes: str) -> int:
    monkeypatch.setattr("langfuse.Langfuse", without_network(prompts=prompts))
    values = {"TACTICLENS_ASSISTANT_CONFIG": str(CONFIG), **changes}
    monkeypatch.setattr(push_prompt, "Settings", lambda: keys(**values))
    return push_prompt.main()


def test_ob09_the_script_copies_the_prompt_that_the_assistant_uses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompts = PromptServer()

    assert run(monkeypatch, prompts) == 0
    assert "version 1" in capsys.readouterr().out
    assert run(monkeypatch, prompts) == 0
    assert "nothing to do" in capsys.readouterr().out

    config = load_assistant_config(CONFIG)
    (version,) = prompts.versions
    assert version["prompt"] == config.system_prompt
    assert version["name"] == config.prompt.name


def test_ob09_without_keys_the_script_says_which_and_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompts = PromptServer()

    assert run(monkeypatch, prompts, LANGFUSE_SECRET_KEY="") == 2

    assert "LANGFUSE_SECRET_KEY" in capsys.readouterr().err
    assert prompts.requests == []


def test_ob09_a_langfuse_that_refuses_is_a_failure_of_the_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompts = PromptServer()
    prompts.down = True

    assert run(monkeypatch, prompts) == 2

    assert "could not be copied" in capsys.readouterr().err
