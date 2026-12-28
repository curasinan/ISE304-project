"""scripts/check_stack.py: looks at a running ``docker compose up`` from outside.

Docker and the containers are stood in for; that they really start is scenario OB-05.
"""

import io
import json
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
import yaml

import check_stack
import gen_test_results

ROOT = Path(__file__).parents[1]
Change = Callable[[dict[Any, Any]], Any]
RULES = '{"data": {"groups": [{"rules": [{"health": "ok"}, {"health": "ok"}]}]}}'
SOURCE = "/api/datasources/uid/tacticlens-prometheus/health"
HEALTH = '{"status": "ok", "login": "backend", "tracing": "off"}'
REFUSAL = '{"code": "invalid_credentials", "message": "A valid bearer token is required."}'


# tacticlens_http_requests_total{job="tacticlens-backend",route="/api/matches/{match_id}/metrics"}
METRICS_API = (
    "/api/v1/query?query=tacticlens_http_requests_total%7Bjob%3D%22tacticlens-backend%22%2C"
    "route%3D%22%2Fapi%2Fmatches%2F%7Bmatch_id%7D%2Fmetrics%22%7D"
)


def targets(backend: str) -> str:
    jobs = {"tacticlens-ai": "up", "tacticlens-backend": backend}
    active = [{"labels": {"job": job}, "health": health} for job, health in jobs.items()]
    return json.dumps({"data": {"activeTargets": active}})


def container(name: str, state: str = "running", health: str = "healthy", code: int = 0) -> Any:
    return {"Service": name, "State": state, "Health": health, "ExitCode": code, "Publishers": []}


def healthy_stack() -> dict[Any, Any]:
    """What ``docker compose ps`` and the addresses say when all is well."""
    return {
        "containers": [
            container("ai"),
            container("ollama"),
            container("ollama-pull", "exited", ""),
            container("prometheus"),
            container("grafana"),
            container("frontend"),
            container("db"),
            container("redis"),
            container("backend"),
            container("worker"),
        ],
        ("frontend", "/"): (200, '<!doctype html><div id="root"></div>'),
        ("frontend", "/matches/m-001"): (200, '<!doctype html><div id="root"></div>'),
        ("frontend", "/assistant/ask"): (401, REFUSAL),
        ("frontend", "/assistant/ask", "unknown"): (401, REFUSAL),
        ("frontend", "/api/auth/me"): (401, '{"code": "invalid_token", "message": "x"}'),
        ("frontend", "/metrics"): (200, '<!doctype html><div id="root"></div>'),
        ("frontend", "/api/metrics"): (404, "{}"),
        ("frontend", "/assistant/../metrics"): (503, "{}"),
        ("frontend", "/api/../metrics"): (200, '<!doctype html><div id="root"></div>'),
        ("ai", "/health"): (200, HEALTH),
        ("ai", "/assistant/ask"): (401, "{}"),
        ("ai", "/metrics"): (200, "tacticlens_usage_store_up 1.0\n"),
        ("prometheus", "/api/v1/targets"): (200, targets("up")),
        ("prometheus", METRICS_API): (200, '{"data": {"result": [{"value": [1, "0"]}]}}'),
        ("prometheus", "/api/v1/rules"): (200, RULES),
        ("grafana", "/api/dashboards/uid/tacticlens-ai"): (200, "{}"),
        ("grafana", "/api/dashboards/uid/tacticlens-app"): (200, "{}"),
        ("grafana", SOURCE): (200, '{"status": "OK"}'),
        ("grafana", "/api/admin/settings"): (403, "{}"),
    }


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> dict[Any, Any]:
    values = healthy_stack()
    monkeypatch.setattr(check_stack, "containers", lambda: values["containers"])

    def ask(service: str, path: str, *, token: str | None = None, **_: Any) -> tuple[int, str]:
        return values[service, path] if token is None else values[service, path, "unknown"]

    monkeypatch.setattr(check_stack, "ask", ask)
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
        (lambda s: s["containers"][0].update(State="restarting"), "container ai"),
        (lambda s: s["containers"][2].update(ExitCode=1), "ollama-pull"),
        (lambda s: s.update({("ai", "/health"): (503, "{}")}), "/health"),
        (lambda s: s.update({("ai", "/assistant/ask"): (200, "{}")}), "without a token"),
        (lambda s: s.update({("ai", "/metrics"): (200, "python_info 1\n")}), "/metrics"),
        (
            lambda s: s.update({("prometheus", "/api/v1/targets"): (200, '{"data": {}}')}),
            "Prometheus reads the AI service and the backend",
        ),
        (
            lambda s: s.update({("prometheus", "/api/v1/targets"): (200, targets("down"))}),
            "Prometheus reads the AI service and the backend",
        ),
        # The backend has another address for the metrics than the dashboard and the alert.
        (
            lambda s: s.update({("prometheus", METRICS_API): (200, '{"data": {"result": []}}')}),
            "metrics API",
        ),
        (
            lambda s: s.update({("prometheus", "/api/v1/rules"): (200, '{"data": {}}')}),
            "alerts",
        ),
        (
            lambda s: s.update(
                {("prometheus", "/api/v1/rules"): (200, RULES.replace('"ok"', '"err"', 1))}
            ),
            "alerts",
        ),
        (
            lambda s: s.update({("grafana", SOURCE): (500, '{"status": "ERROR"}')}),
            "Grafana reaches Prometheus",
        ),
        (
            lambda s: s.update({("grafana", "/api/dashboards/uid/tacticlens-ai"): (404, "{}")}),
            "dashboard",
        ),
        (
            lambda s: s.update({("grafana", "/api/dashboards/uid/tacticlens-app"): (404, "{}")}),
            "dashboard",
        ),
        (
            lambda s: s.update({("grafana", "/api/admin/settings"): (200, "{}")}),
            "nobody is an administrator",
        ),
        (lambda s: s.update({("ai", "/health"): (0, "connection refused")}), "/health"),
        (lambda s: s["containers"][5].update(Health="unhealthy"), "frontend"),
        (lambda s: s["containers"].pop(6), "container db"),
        (lambda s: s["containers"][7].update(State="exited"), "redis"),
        (lambda s: s.update({("frontend", "/"): (200, "Welcome to nginx!")}), "web client"),
        (lambda s: s.update({("frontend", "/matches/m-001"): (404, "")}), "web client"),
        (
            lambda s: s.update({("frontend", "/assistant/ask"): (404, REFUSAL)}),
            "reaches the assistant",
        ),
        # The answer of a page in place of the service, and the format of an older version.
        (
            lambda s: s.update({("frontend", "/assistant/ask"): (401, "<html>")}),
            "reaches the assistant",
        ),
        (
            lambda s: s.update({("frontend", "/assistant/ask"): (401, '{"error": {"code": "x"}}')}),
            "reaches the assistant",
        ),
        (lambda s: s["containers"][8].update(Health="unhealthy"), "container backend"),
        (lambda s: s["containers"][9].update(State="restarting", Health=""), "container worker"),
        (lambda s: s["containers"].pop(9), "container worker"),
        (
            lambda s: s.update({("frontend", "/api/auth/me"): (502, "<html>")}),
            "reaches the backend",
        ),
        # What the proxy says when the backend is not there. It was a good answer until there
        # was a backend.
        (
            lambda s: s.update(
                {
                    ("frontend", "/api/auth/me"): (
                        503,
                        '{"code": "service_unavailable", "message": "x"}',
                    )
                }
            ),
            "reaches the backend",
        ),
        # The assistant works, but it cannot ask the backend who sends a token.
        (
            lambda s: s.update(
                {
                    ("frontend", "/assistant/ask", "unknown"): (
                        503,
                        '{"code": "auth_unavailable", "message": "x"}',
                    )
                }
            ),
            "the assistant asks the backend",
        ),
        # A service without the address of the backend, and one of an older version: both refuse
        # every token by themselves.
        (
            lambda s: s.update(
                {("ai", "/health"): (200, HEALTH.replace("backend", "development"))}
            ),
            "login of the backend",
        ),
        (
            lambda s: s.update({("ai", "/health"): (200, '{"status": "ok"}')}),
            "login of the backend",
        ),
        (
            lambda s: s.update({("frontend", "/metrics"): (200, "tacticlens_usage_store_up 1.0")}),
            "stay inside",
        ),
        (
            lambda s: s.update(
                {("frontend", "/assistant/../metrics"): (200, "tacticlens_llm_calls_total 1")}
            ),
            "stay inside",
        ),
        (
            lambda s: s.update(
                {("frontend", "/api/../metrics"): (200, "tacticlens_http_requests_total 1")}
            ),
            "stay inside",
        ),
    ],
)
def test_a_part_that_does_not_work_is_named(
    change: Change, named: str, stack: dict[Any, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    change(stack)
    assert check_stack.main([]) == 1
    (line,) = [x for x in capsys.readouterr().out.splitlines() if x.startswith("FAILED")]
    assert named in line


def test_every_container_of_the_compose_file_is_looked_at() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
    looked_at = {
        name.split()[1] for name, _ in check_stack.checks(ollama=True) if "container" in name
    }
    assert looked_at == set(compose["services"])


def test_a_part_may_need_some_time(stack: dict[Any, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_stack, "PATIENCE_SECONDS", 60)
    stack["prometheus", "/api/v1/targets"] = (200, '{"data": {}}')
    waited: list[float] = []

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        stack.update({k: v for k, v in healthy_stack().items() if k != "containers"})

    monkeypatch.setattr(check_stack.time, "sleep", sleep)

    assert check_stack.main([]) == 0
    assert waited == [1]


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
    assert {"ops/frontend/Dockerfile", "ops/frontend/nginx.conf"} <= set(inputs)
    source = "src/tacticlens_ai"
    assert {f"{source}/auth/backend.py", f"{source}/usage/postgres.py"} <= set(inputs)
    mounted = [file for part in ("backend", "grafana") for file in (ROOT / "ops" / part).rglob("*")]
    files = {str(f.relative_to(ROOT)) for f in mounted if f.suffix in {".py", ".json", ".yml"}}
    assert files <= set(inputs)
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


# --- Docker and the ports -----------------------------------------------------------------


def test_the_containers_are_the_ones_that_docker_names_ended_ones_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def docker(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        lines = [json.dumps(container("ai")), json.dumps(container("ollama-pull", "exited"))]
        return subprocess.CompletedProcess(command, 0, stdout="\n".join(lines) + "\n")

    monkeypatch.setattr(check_stack.subprocess, "run", docker)

    assert [c["Service"] for c in check_stack.containers()] == ["ai", "ollama-pull"]
    assert commands == [["docker", "compose", "ps", "--all", "--format", "json"]]


def test_a_token_goes_into_the_header(monkeypatch: pytest.MonkeyPatch) -> None:
    ai = container("ai")
    ai["Publishers"] = [{"TargetPort": 8000, "PublishedPort": 18100}]
    monkeypatch.setattr(check_stack, "containers", lambda: [ai])
    sent: list[str | None] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> None:
        sent.append(request.get_header("Authorization"))
        raise ConnectionRefusedError

    monkeypatch.setattr(check_stack.urllib.request, "urlopen", urlopen)

    check_stack.ask("ai", "/assistant/ask", token="abc")  # noqa: S106
    check_stack.ask("ai", "/assistant/ask")

    assert sent == ["Bearer abc", None]


def published(monkeypatch: pytest.MonkeyPatch, answer: Exception) -> list[str]:
    """The service on a port that was changed in .env; notes the addresses that are asked."""
    ai = container("ai")
    ai["Publishers"] = [
        {"TargetPort": 9999, "PublishedPort": 1},
        {"TargetPort": 8000, "PublishedPort": 18100},
    ]
    monkeypatch.setattr(check_stack, "containers", lambda: [container("ollama"), ai])
    asked: list[str] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> None:
        asked.append(f"{request.get_method()} {request.full_url}")
        raise answer

    monkeypatch.setattr(check_stack.urllib.request, "urlopen", urlopen)
    return asked


def test_the_port_is_the_one_that_docker_has_published(monkeypatch: pytest.MonkeyPatch) -> None:
    # Only Docker Compose reads .env, and a variable of this shell says nothing about the
    # containers that run.
    monkeypatch.setenv("TACTICLENS_AI_PORT", "1")
    refusal = urllib.error.HTTPError("http://x", 401, "", Message(), io.BytesIO(b"no token"))
    asked = published(monkeypatch, refusal)

    # An answer that says no is an answer.
    assert check_stack.ask("ai", "/assistant/ask", body={"question": "?"}) == (401, "no token")
    assert asked == ["POST http://127.0.0.1:18100/assistant/ask"]


def test_a_service_that_cannot_be_reached_has_no_status(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = published(monkeypatch, ConnectionRefusedError("refused"))

    assert check_stack.ask("ai", "/health")[0] == 0
    # Its container is not there: no other program is asked in its place.
    assert check_stack.ask("grafana", "/api/health")[0] == 0
    assert asked == ["GET http://127.0.0.1:18100/health"]
