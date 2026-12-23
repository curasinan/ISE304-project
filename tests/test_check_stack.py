"""scripts/check_stack.py: looks at a running ``docker compose up`` from outside.

Docker and the containers are stood in for; that they really start is scenario OB-05.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import check_stack
import gen_test_results

ROOT = Path(__file__).parents[1]
Change = Callable[[dict[Any, Any]], Any]


def container(name: str, state: str = "running", health: str = "healthy", code: int = 0) -> Any:
    return {"Service": name, "State": state, "Health": health, "ExitCode": code}


def healthy_stack() -> dict[Any, Any]:
    """What ``docker compose ps`` and the four addresses say when all is well."""
    return {
        "containers": [
            container("ai"),
            container("ollama"),
            container("ollama-pull", "exited", ""),
            container("prometheus"),
            container("grafana"),
        ],
        ("ai", "/health"): (200, '{"status": "ok", "tracing": "off"}'),
        ("ai", "/assistant/ask"): (401, "{}"),
        ("ai", "/metrics"): (200, "tacticlens_usage_store_up 1.0\n"),
        ("prometheus", "/api/v1/targets"): (
            200,
            '{"data": {"activeTargets": [{"labels": {"job": "tacticlens-ai"}, "health": "up"}]}}',
        ),
        ("prometheus", "/api/v1/rules"): (
            200,
            '{"data": {"groups": [{"rules": [{"name": "A", "health": "ok"}]}]}}',
        ),
        ("grafana", "/api/dashboards/uid/tacticlens-ai"): (200, "{}"),
        ("grafana", "/api/datasources/uid/tacticlens-prometheus/health"): (200, '{"status": "OK"}'),
        ("grafana", "/api/admin/settings"): (403, "{}"),
    }


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> dict[Any, Any]:
    values = healthy_stack()
    monkeypatch.setattr(check_stack, "containers", lambda: values["containers"])
    monkeypatch.setattr(check_stack, "ask", lambda service, path, **_: values[service, path])
    monkeypatch.setattr(check_stack, "PATIENCE_SECONDS", 0)
    return values


def test_a_stack_that_works_passes(
    stack: dict[Any, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_stack.main([]) == 0
    assert "FAILED" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (lambda s: s["containers"].pop(3), "prometheus"),
        (lambda s: s["containers"][1].update(Health="unhealthy"), "ollama"),
        (lambda s: s["containers"][2].update(ExitCode=1), "ollama-pull"),
        (lambda s: s.update({("ai", "/health"): (503, "{}")}), "/health"),
        (lambda s: s.update({("ai", "/assistant/ask"): (200, "{}")}), "without a token"),
        (lambda s: s.update({("ai", "/metrics"): (200, "python_info 1\n")}), "/metrics"),
        (
            lambda s: s.update({("prometheus", "/api/v1/targets"): (200, '{"data": {}}')}),
            "Prometheus reads the service",
        ),
        (
            lambda s: s.update({("prometheus", "/api/v1/rules"): (200, '{"data": {}}')}),
            "alerts",
        ),
        (
            lambda s: s.update({("grafana", "/api/dashboards/uid/tacticlens-ai"): (404, "{}")}),
            "dashboard",
        ),
        (
            lambda s: s.update({("grafana", "/api/admin/settings"): (200, "{}")}),
            "nobody is an administrator",
        ),
        (lambda s: s.update({("ai", "/health"): (0, "connection refused")}), "/health"),
    ],
)
def test_a_part_that_does_not_work_is_named(
    change: Change, named: str, stack: dict[Any, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    change(stack)
    assert check_stack.main([]) == 1
    (line,) = [x for x in capsys.readouterr().out.splitlines() if x.startswith("FAILED")]
    assert named in line


def test_a_model_that_is_still_downloading_is_not_ready(stack: dict[Any, Any]) -> None:
    stack["containers"][2].update(State="running")
    assert check_stack.main([]) == 1


def test_the_build_on_github_leaves_the_large_model_out(stack: dict[Any, Any]) -> None:
    del stack["containers"][1:3]
    assert check_stack.main([]) == 1
    assert check_stack.main(["--without-ollama"]) == 0


def test_only_a_whole_stack_becomes_a_record(
    stack: dict[Any, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check_stack, "RECORDS", tmp_path)
    assert check_stack.main(["--without-ollama", "--record"]) == 2
    assert list(tmp_path.iterdir()) == []

    assert check_stack.main(["--record"]) == 0

    # The generator of docs/test-results.md accepts it, and the files are the ones of now.
    catalog = gen_test_results.load_catalog(ROOT / "tests/scenarios.toml")
    (record,) = gen_test_results.load_records(tmp_path, ROOT, catalog.scenarios)
    assert record.changed_inputs == ()
    assert record.scenarios["OB-05"][0] == "PASS"
    inputs = json.loads((tmp_path / "ob-05.json").read_text("utf-8"))["inputs"]
    assert {"Dockerfile", "docker-compose.yml", "uv.lock"} <= set(inputs)
    assert ".env" not in inputs


def test_a_stack_that_does_not_work_is_recorded_as_failed(
    stack: dict[Any, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check_stack, "RECORDS", tmp_path)
    stack["ai", "/health"] = (503, "{}")

    assert check_stack.main(["--record"]) == 1

    result = json.loads((tmp_path / "ob-05.json").read_text("utf-8"))["scenarios"]["OB-05"]
    assert result["status"] == "FAIL"
    assert "/health" in result["actual"]
