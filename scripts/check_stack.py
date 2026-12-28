"""Check a running ``docker compose up`` from outside, without a model call.

    docker compose up --build --detach
    uv run python scripts/check_stack.py

It looks at the containers, asks the web client, the services behind it, Prometheus and
Grafana on the ports that Docker has published, and prints one line for each check. It gives the
containers some time to start; the download of the local model takes longer.
``--without-ollama`` is for a machine that has not started Ollama (the build on GitHub);
``--record`` keeps the result as evidence for scenario OB-05 in docs/runs/.

Exit codes: 0 all checks passed, 1 a check failed, 2 the command cannot be run like this.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "docs" / "runs"
PATIENCE_SECONDS = 90  # to start, and until Prometheus has read the service once
PORTS = {"frontend": 8080, "ai": 8000, "prometheus": 9090, "grafana": 3000}  # inside
INPUTS = (
    ".dockerignore",
    "Dockerfile",
    "config/logging.json",
    "config/models.toml",
    "docker-compose.yml",
    "ops/backend/monitored.py",
    "ops/backend/sample_report.py",
    "ops/frontend/Dockerfile",
    "ops/frontend/Dockerfile.dockerignore",
    "ops/frontend/nginx.conf",
    "ops/grafana/dashboards/ai-layer.json",
    "ops/grafana/dashboards/application.json",
    "ops/grafana/provisioning/dashboards/tacticlens.yml",
    "ops/grafana/provisioning/datasources/prometheus.yml",
    "ops/prometheus/alerts.yml",
    "ops/prometheus/prometheus.yml",
    "src/tacticlens_ai/api/ops.py",
    "src/tacticlens_ai/auth/backend.py",
    "src/tacticlens_ai/main.py",
    "src/tacticlens_ai/observability/metrics.py",
    "src/tacticlens_ai/settings.py",
    "src/tacticlens_ai/usage/postgres.py",
    "uv.lock",
)
Check = tuple[str, Callable[[], bool]]


def containers() -> list[dict[str, Any]]:
    done = subprocess.run(
        ["docker", "compose", "ps", "--all", "--format", "json"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [json.loads(line) for line in done.stdout.splitlines()]


def published_port(service: str) -> int | None:
    """Where Docker has published it: the port can be changed in the shell and in .env."""
    for container in containers():
        if container["Service"] == service:
            for port in container["Publishers"] or []:
                if port["TargetPort"] == PORTS[service] and port["PublishedPort"]:
                    return port["PublishedPort"]
    return None


def ask(
    service: str, path: str, *, body: dict[str, Any] | None = None, token: str | None = None
) -> tuple[int, str]:
    """The status and the text of an answer; status 0 when there is none."""
    port = published_port(service)
    if port is None:
        return 0, f"{service} is not running"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}
        | ({} if token is None else {"Authorization": f"Bearer {token}"}),
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310
            return answer.status, answer.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except OSError as error:
        return 0, str(error)


def _data(service: str, path: str) -> dict[str, Any]:
    status, text = ask(service, path)
    return json.loads(text).get("data", {}) if status == 200 else {}


def _container_works(name: str) -> bool:
    for container in containers():
        if container["Service"] == name:
            return container["State"] == "running" and container["Health"] == "healthy"
    return False


def _model_downloaded() -> bool:
    return any(
        c["Service"] == "ollama-pull" and c["State"] == "exited" and c["ExitCode"] == 0
        for c in containers()
    )


def _services_are_read() -> bool:
    targets = _data("prometheus", "/api/v1/targets").get("activeTargets", [])
    health = {t["labels"]["job"]: t["health"] for t in targets}
    return health == {"tacticlens-ai": "up", "tacticlens-backend": "up"}


def _metrics_api_is_measured() -> bool:
    """Whether the backend has the address that the dashboard and the alert for NFR-04 name."""
    route = "/api/matches/{match_id}/metrics"
    query = f'tacticlens_http_requests_total{{job="tacticlens-backend",route="{route}"}}'
    parameters = urllib.parse.urlencode({"query": query})
    return bool(_data("prometheus", f"/api/v1/query?{parameters}").get("result"))


def _alerts_work() -> bool:
    groups = _data("prometheus", "/api/v1/rules").get("groups", [])
    states = [rule["health"] for group in groups for rule in group["rules"]]
    return bool(states) and set(states) == {"ok"}


def _web_client(path: str) -> bool:
    status, text = ask("frontend", path)
    return status == 200 and '<div id="root">' in text


def _is_refusal(answer: tuple[int, str]) -> bool:
    """Whether it is a 401 in the format that the web client reads."""
    status, text = answer
    try:
        body = json.loads(text)
    except ValueError:
        return False
    return status == 401 and isinstance(body, dict) and {"code", "message"} <= body.keys()


def _service_works() -> bool:
    status, text = ask("ai", "/health")
    # Without the address of the backend, or in an older version, it refuses every token itself.
    return status == 200 and json.loads(text).get("login") == "backend"


def _metrics_stay_inside() -> bool:
    paths = ("/metrics", "/api/metrics", "/assistant/../metrics", "/api/../metrics")
    answers = [ask("frontend", path) for path in paths]
    return all(status and "tacticlens_" not in text for status, text in answers)


def checks(*, ollama: bool) -> Iterator[Check]:
    names = ["frontend", "backend", "worker", "db", "redis", "ai", "prometheus", "grafana"]
    for name in [*names, "ollama"] if ollama else names:
        yield f"container {name} is healthy", lambda name=name: _container_works(name)
    if ollama:
        yield "container ollama-pull has downloaded the local model", _model_downloaded
    question = {"team_id": "t-01", "match_id": "m-001", "question": "?"}
    dashboards = [f"/api/dashboards/uid/tacticlens-{name}" for name in ("app", "ai")]
    source = "/api/datasources/uid/tacticlens-prometheus/health"
    yield (
        "the frontend shows the web client, on the address of a page too",
        lambda: _web_client("/") and _web_client("/matches/m-001"),
    )
    yield (
        "the frontend reaches the assistant, which refuses a question without a token",
        lambda: _is_refusal(ask("frontend", "/assistant/ask", body=question)),
    )
    yield (
        "the frontend reaches the backend, which tells a stranger nothing",
        lambda: _is_refusal(ask("frontend", "/api/auth/me")),
    )
    yield (
        # 503 here: the assistant cannot reach the backend, so nobody can ask anything.
        "the assistant asks the backend, which does not know the token",
        lambda: _is_refusal(ask("frontend", "/assistant/ask", body=question, token="unknown")),  # noqa: S106
    )
    yield "behind the frontend, the numbers of the services stay inside", _metrics_stay_inside
    yield (
        "GET /health says that the service can work, with the login of the backend",
        _service_works,
    )
    yield (
        "a question without a token is refused",
        lambda: ask("ai", "/assistant/ask", body=question)[0] == 401,
    )
    yield (
        "GET /metrics has the numbers of the service",
        lambda: "tacticlens_usage_store_up 1.0" in ask("ai", "/metrics")[1],
    )
    yield "Prometheus reads the AI service and the backend", _services_are_read
    yield "Prometheus knows the metrics API of the backend (NFR-04)", _metrics_api_is_measured
    yield "Prometheus evaluates the alerts", _alerts_work
    yield (
        "Grafana has the dashboards of the application and of the AI layer",
        lambda: all(ask("grafana", path)[0] == 200 for path in dashboards),
    )
    yield "Grafana reaches Prometheus", lambda: ask("grafana", source)[0] == 200
    yield (
        "in Grafana nobody is an administrator without a login",
        lambda: ask("grafana", "/api/admin/settings")[0] in (401, 403),
    )


def _passes(check: Callable[[], bool], deadline: float) -> bool:
    """Whether it passes now, or before all checks together have run out of time."""
    while not check():
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)
    return True


def _record(failed: Sequence[str], passed: int) -> None:
    commit = subprocess.run(
        ["git", "describe", "--always", "--dirty"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    actual = f"{passed} of {passed + len(failed)} checks of the running containers passed"
    record = {
        "title": "docker compose up on one computer",
        "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "commit": commit.stdout.strip() or "unknown",
        "command": "docker compose up --build --detach; "
        "uv run python scripts/check_stack.py --record",
        "inputs": {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in INPUTS},
        "scenarios": {
            "OB-05": {
                "status": "FAIL" if failed else "PASS",
                "actual": f"{actual}; failed: {', '.join(failed)}" if failed else actual,
            }
        },
    }
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    (RECORDS / "ob-05.json").write_text(text, "utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a running docker compose stack.")
    parser.add_argument("--without-ollama", action="store_true", help="Ollama was not started")
    parser.add_argument("--record", action="store_true", help="keep the result in docs/runs/")
    arguments = parser.parse_args(argv)
    if arguments.record and arguments.without_ollama:
        print("--record needs the whole stack, Ollama too.", file=sys.stderr)
        return 2
    deadline = time.monotonic() + PATIENCE_SECONDS
    passed, failed = 0, []
    for name, check in checks(ollama=not arguments.without_ollama):
        if _passes(check, deadline):
            passed += 1
            print(f"ok      {name}")
        else:
            failed.append(name)
            print(f"FAILED  {name}")
    if arguments.record:
        _record(failed, passed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
