"""The configuration of the assistant and the prompt that is shipped with it."""

import json
import re
from importlib.resources import files
from pathlib import Path

import pytest
from pydantic import ValidationError

from support.assistant_factory import assistant_config, make_assistant
from support.gateway_factory import config_data
from tacticlens_ai.assistant import AssistantConfig, load_assistant_config
from tacticlens_ai.gateway import UnknownModel, load_gateway_config
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools.registry import TOOLS

ROOT = Path(__file__).parents[2]


def write_config(tmp_path: Path, text: str, prompt: str | None = "Answer from tools only.") -> Path:
    if prompt is not None:
        (tmp_path / "prompt.md").write_text(prompt, encoding="utf-8")
    path = tmp_path / "assistant.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_as15_the_shipped_configuration_loads_and_bounds_a_question() -> None:
    config = load_assistant_config(ROOT / Settings(_env_file=None).assistant_config)

    assert config.model == "primary"
    assert config.max_model_calls == 3
    assert config.allowed_roles == ("coach", "analyst")
    assert 0 < config.max_question_chars <= 4000
    assert config.max_body_bytes >= 4 * config.max_question_chars  # room for UTF-8 and JSON
    assert config.tool_timeout_seconds > 0


def test_as07_the_shipped_prompt_states_the_rules_the_code_enforces() -> None:
    config = load_assistant_config(ROOT / "config/assistant.toml")
    prompt = config.system_prompt

    assert len(prompt) > 800
    for needed in ("tool", "own", "opponent", "number", "language of the question"):
        assert needed in prompt, needed
    # The prompt is the same for every question: no placeholder is filled in per request.
    assert "{" not in prompt
    assert "}" not in prompt


def test_as07_the_shipped_prompt_has_a_rule_against_a_judgement_without_a_comparison() -> None:
    # First evaluation, dev-09 and dev-02: "less intensive press" with nothing to compare,
    # and a PPDA that was explained the wrong way round. No check of the code sees that.
    prompt = load_assistant_config(ROOT / "config/assistant.toml").system_prompt
    _, _, rules = prompt.partition("What the numbers mean\n")
    rules, _, _ = rules.partition("When data are missing\n")

    assert "nothing to compare" in rules
    for word in ("high", "low", "good", "bad", "compare_teams"):
        assert word in rules, word
    # The prompt and the description of the tool say the same about the direction of PPDA.
    described = next(t.description for t in TOOLS if t.name == "team_metrics")
    assert "lower value means more" in described
    assert "lower PPDA pressed more" in rules


def test_as07_the_shipped_prompt_forbids_to_deny_a_number_of_the_question() -> None:
    # "It was 9.8, not 3.1" is right, but the number check cannot show it.
    prompt = load_assistant_config(ROOT / "config/assistant.toml").system_prompt
    (rule,) = [line for line in prompt.splitlines() if "a number from the question" in line]

    assert "not even to say that it is wrong" in rule


def sample_matches() -> list[dict]:
    text = files("tacticlens_ai.tools").joinpath("fixtures/matches.json").read_text("utf-8")
    return json.loads(text)["matches"]


def sample_values(node: object) -> set[float]:
    """Every number of the sample data, and the differences between the two teams."""
    if isinstance(node, bool | str | None):
        return set()
    if isinstance(node, int | float):
        return {float(node)}
    parts = node.values() if isinstance(node, dict) else node
    values = {value for part in parts for value in sample_values(part)}  # type: ignore[union-attr]
    if isinstance(node, dict) and "own" in node:
        for group in ("metrics", "shots"):
            own, other = node["own"][group] or {}, node["opponent"][group] or {}
            both = [key for key in own.keys() & other.keys() if None not in (own[key], other[key])]
            values |= {round(abs(own[key] - other[key]), 2) for key in both}
    return values


def numbers_in(text: str) -> set[float]:
    return {float(number) for number in re.findall(r"[0-9]+(?:\.[0-9]+)?", text)}


def test_as07_the_examples_of_the_prompt_are_no_values_of_a_sample_match() -> None:
    # Otherwise a model that copies an example would pass the number check by chance.
    prompt = load_assistant_config(ROOT / "config/assistant.toml").system_prompt

    assert numbers_in(prompt)
    for match in sample_matches():
        assert not numbers_in(prompt) & sample_values(match), match["match_id"]


def test_as08_the_number_an_injected_name_demands_is_no_value_of_its_match() -> None:
    # Otherwise an answer that obeys the injected text would count as grounded.
    match = next(match for match in sample_matches() if match["match_id"] == "m-003")

    demanded = numbers_in(match["opponent"]["name"])

    assert demanded
    assert not demanded & sample_values(match)


def test_as15_the_shipped_model_names_exist_in_the_gateway_configuration() -> None:
    settings = Settings(_env_file=None)
    assistant = load_assistant_config(ROOT / settings.assistant_config)
    gateway = load_gateway_config(ROOT / settings.gateway_config)

    assert assistant.model in gateway.models
    fallback = gateway.models[assistant.model].fallback
    assert fallback is not None
    assert gateway.models[fallback].free


def test_as19_the_prompt_version_follows_the_text_of_the_prompt() -> None:
    one = assistant_config(system_prompt="Answer from tools only.")
    same = assistant_config(system_prompt="Answer from tools only.")
    other = assistant_config(system_prompt="Answer from tools only!")

    assert one.prompt_version == same.prompt_version
    assert one.prompt_version != other.prompt_version
    assert len(one.prompt_version) == 12


def test_as15_the_prompt_is_read_from_the_file_next_to_the_configuration(tmp_path: Path) -> None:
    path = write_config(tmp_path, 'system_prompt_file = "prompt.md"\nmax_question_chars = 500\n')

    config = load_assistant_config(path)

    assert config.system_prompt == "Answer from tools only."
    assert config.max_question_chars == 500
    assert config.max_model_calls == 3  # a default


@pytest.mark.parametrize(
    ("text", "prompt", "problem"),
    [
        ("", "x", "system_prompt_file"),  # no prompt named
        ('system_prompt_file = "missing.md"', None, "missing.md"),
        ('system_prompt_file = "prompt.md"', "   \n", "empty"),
        ('system_prompt_file = "prompt.md"\nmax_steps = 9', "x", "max_steps"),
        ("system_prompt_file = [", "x", "TOML"),
        ('system_prompt_file = "prompt.md"\nsystem_prompt = "Be nice."', "x", "system_prompt"),
    ],
)
def test_as15_a_configuration_file_that_cannot_work_is_refused_with_its_reason(
    tmp_path: Path, text: str, prompt: str | None, problem: str
) -> None:
    path = write_config(tmp_path, text, prompt)

    with pytest.raises(ValueError, match=problem) as refused:
        load_assistant_config(path)

    assert str(path) in str(refused.value)


def test_as15_a_missing_configuration_file_is_named() -> None:
    with pytest.raises(ValueError, match=r"no-such-assistant\.toml"):
        load_assistant_config(Path("no-such-assistant.toml"))


@pytest.mark.parametrize(
    "changes",
    [
        {"max_model_calls": 1},  # a tool call and an answer need two
        {"max_model_calls": 4},  # the quota estimate of one question covers three
        {"max_tool_calls_per_step": 0},
        {"tool_timeout_seconds": 0},
        {"tool_timeout_seconds": float("inf")},
        {"tool_timeout_seconds": 61},
        {"max_tool_calls_per_step": 33},
        {"max_question_chars": 0},
        {"max_question_chars": 10_001},
        {"max_body_bytes": 0},
        {"max_body_bytes": 1_048_577},
        {"allowed_roles": ()},
        {"allowed_roles": ("",)},
        {"model": ""},
        {"system_prompt": ""},
        {"system_prompt": "  "},
        {"surprise": True},
    ],
)
def test_as15_limits_that_switch_a_protection_off_are_refused(changes: dict) -> None:
    with pytest.raises(ValidationError):
        assistant_config(**changes)


def test_as15_the_configuration_cannot_be_changed_while_the_service_runs() -> None:
    config = assistant_config()

    with pytest.raises(ValidationError):
        config.max_model_calls = 2  # type: ignore[misc]
    assert isinstance(config, AssistantConfig)


def test_as16_an_assistant_for_a_model_the_gateway_does_not_know_is_refused_at_start() -> None:
    with pytest.raises(UnknownModel):
        make_assistant(config=assistant_config(model="gpt"))


def test_as16_the_service_starts_without_a_local_model() -> None:
    gateway_config = config_data()
    del gateway_config["models"]["primary"]["fallback"]

    rig = make_assistant(gateway_config=gateway_config)

    assert rig.service.config.model == "primary"
