"""The files behind ``docker compose up``, as far as they can be checked without Docker.

That everything starts is scenario OB-05 and needs a real run.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

import check_stack
from support.fake_llm import CHEAP, LOCAL, PRIMARY
from tacticlens_ai.api.ops import router as ops_router
from tacticlens_ai.gateway import load_gateway_config
from tacticlens_ai.observability.events import RequestFinished
from tacticlens_ai.observability.metrics import ServiceMetrics
from tacticlens_ai.settings import Settings

ROOT = Path(__file__).parents[1]
OPS = ROOT / "ops"
COMPOSE: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
SERVICES: dict[str, Any] = COMPOSE["services"]
DOCKERFILE = (ROOT / "Dockerfile").read_text("utf-8")


def read(path: str) -> Any:
    return yaml.safe_load((OPS / path).read_text("utf-8"))


# --- docker-compose.yml -----------------------------------------------------------------


def test_the_containers_are_the_ones_of_the_ai_layer() -> None:
    # The backend, the frontend and the database are not started from here.
    assert set(SERVICES) == {"ai", "ollama", "ollama-pull", "prometheus", "grafana"}


def test_every_image_has_a_fixed_version() -> None:
    images = [service["image"] for name, service in SERVICES.items() if name != "ai"]
    images += re.findall(r"^FROM (\S+)", DOCKERFILE, re.MULTILINE)
    for image in images:
        _, _, tag = image.partition(":")
        assert re.match(r"v?\d+\.\d+", tag), image


def test_the_check_script_looks_for_the_ports_inside_the_containers() -> None:
    inside = {
        name: int(port.rpartition(":")[2])
        for name, service in SERVICES.items()
        for port in service.get("ports", [])
    }
    assert inside == check_stack.PORTS


def test_nothing_is_published_beyond_this_computer() -> None:
    published = {name: service.get("ports", []) for name, service in SERVICES.items()}
    for name, ports in published.items():
        for port in ports:
            # A port without an address would be open to the whole network, and Docker
            # goes around the firewall of the computer.
            assert port.startswith("127.0.0.1:"), (name, port)
    # Ollama has no login at all.
    assert {name for name, ports in published.items() if ports} == {"ai", "prometheus", "grafana"}


def test_it_starts_without_an_env_file() -> None:
    assert SERVICES["ai"]["env_file"] == [{"path": ".env", "required": False}]
    # Only the service gets the keys.
    assert all("env_file" not in s for name, s in SERVICES.items() if name != "ai")


def test_the_variables_of_the_service_are_settings_of_the_service() -> None:
    known = {str(field.validation_alias) for field in Settings.model_fields.values()}
    assert set(SERVICES["ai"]["environment"]) <= known


def test_the_model_that_is_downloaded_is_the_one_that_the_gateway_asks_for() -> None:
    local = load_gateway_config(ROOT / "config/models.toml").models["local"].litellm_model
    model = local.removeprefix("ollama_chat/")
    # Only when it is not there: a pull asks the registry first and fails without internet.
    assert SERVICES["ollama-pull"]["entrypoint"] == ["sh", "-c"]
    assert SERVICES["ollama-pull"]["command"] == [f"ollama show {model} || ollama pull {model}"]
    assert SERVICES["ollama-pull"]["image"] == SERVICES["ollama"]["image"]
    # The download takes minutes. The service must not wait for it, or fail with it.
    assert "ollama-pull" not in SERVICES["ai"].get("depends_on", {})


def test_the_local_model_does_not_take_every_processor_core() -> None:
    # With one thread for each core, the threads wait for each other as soon as anything else
    # runs on the computer: 0.3 instead of 20 tokens per second, and every answer times out.
    threads = SERVICES["ollama"]["environment"]["LLAMA_ARG_THREADS"]
    assert threads == "${TACTICLENS_OLLAMA_THREADS:-4}"  # docs/deploy.md asks for at least 4 cores


def test_the_health_check_asks_an_address_that_exists() -> None:
    (path,) = re.findall(r"http://127\.0\.0\.1:8000(/\w+)", DOCKERFILE)
    assert path in {route.path for route in ops_router.routes}


# --- the image --------------------------------------------------------------------------


def test_only_named_files_reach_the_build() -> None:
    lines = (ROOT / ".dockerignore").read_text("utf-8").splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]
    # Everything is left out, .env and the PDFs too, and then a few names are let in.
    assert rules[0] == "*"
    let_in = {rule[1:] for rule in rules if rule.startswith("!")}
    assert let_in == {"pyproject.toml", "uv.lock", "README.md", "src", "config"}


def test_the_service_does_not_run_as_root() -> None:
    last_stage = DOCKERFILE.rpartition("\nFROM ")[2]
    assert re.search(r"^USER (?!root|0\b)\S+", last_stage, re.MULTILINE)


# --- Prometheus and Grafana -------------------------------------------------------------


def exported() -> dict[str, set[str]]:
    """Every series that ``GET /metrics`` can hold, with the names of its labels."""
    metrics = ServiceMetrics((PRIMARY, CHEAP, LOCAL))
    metrics.request_finished(RequestFinished("/assistant/ask", "POST", 200, 1.0))
    series: dict[str, set[str]] = {}
    for metric in metrics.registry.collect():
        for sample in metric.samples:
            series.setdefault(sample.name, set()).update(sample.labels)
    return series


def queries(node: Any) -> Iterator[str]:
    """Every query in a dashboard or in a file of rules."""
    if isinstance(node, dict):
        yield from (value for key, value in node.items() if key == "expr")
        node = list(node.values())
    if isinstance(node, list):
        for part in node:
            yield from queries(part)


def dashboard() -> dict[str, Any]:
    (path,) = (OPS / "grafana/dashboards").glob("*.json")
    return json.loads(path.read_text("utf-8"))


def assert_exported(expressions: list[str]) -> None:
    series = exported()
    assert expressions
    for expression in expressions:
        for name, labels in re.findall(r"(tacticlens_\w+)(?:\{([^}]*)\})?", expression):
            assert name in series, (name, expression)
            asked = set(re.findall(r"(\w+)\s*(?:=~|!~|!=|=)", labels))
            assert asked <= series[name], (name, asked - series[name])
        # Labels that a sum is split by. "job" and "instance" come from Prometheus.
        used = set().union(*(series[n] for n in re.findall(r"tacticlens_\w+", expression)), ())
        for group in re.findall(r"\bby\s*\(([^)]*)\)", expression):
            assert {label.strip() for label in group.split(",")} <= used, expression


def test_ob10_the_dashboard_asks_for_metrics_that_the_service_has() -> None:
    assert_exported(list(queries(dashboard())))


def test_ob10_no_event_falls_between_two_bars() -> None:
    # An increase needs two samples in its window. Windows as long as a bar leave out what
    # happens between the last sample of one bar and the first of the next.
    for query in queries(dashboard()):
        assert "[$__interval]" not in query, query


def test_ob10_the_alerts_ask_for_metrics_that_the_service_has() -> None:
    rules = [rule for group in read("prometheus/alerts.yml")["groups"] for rule in group["rules"]]
    assert_exported([rule["expr"] for rule in rules if "tacticlens_" in rule["expr"]])
    for rule in rules:
        assert rule["annotations"].keys() == {"summary", "description"}, rule["alert"]
        assert rule["labels"]["severity"] in {"critical", "warning"}, rule["alert"]


def test_ob10_every_alert_has_a_test_of_its_own() -> None:
    # The tests themselves run in promtool (.github/workflows/ai-ci.yml).
    rules = [rule for group in read("prometheus/alerts.yml")["groups"] for rule in group["rules"]]
    tested = [
        (check["alertname"], bool(check["exp_alerts"]))
        for test in read("prometheus/alerts.test.yml")["tests"]
        for check in test["alert_rule_test"]
    ]
    for rule in rules:
        assert (rule["alert"], True) in tested, rule["alert"]
        assert (rule["alert"], False) in tested, rule["alert"]


def test_ob10_the_dashboard_shows_what_the_requirements_ask_for() -> None:
    # FR-48 and NFR-18: requests, errors and latency; calls, latency, tokens and cost.
    text = "\n".join(queries(dashboard()))
    for name in (
        "tacticlens_http_requests_total",
        "tacticlens_http_request_duration_seconds_bucket",
        "tacticlens_llm_calls_total",
        "tacticlens_llm_errors_total",
        "tacticlens_llm_call_duration_seconds_bucket",
        "tacticlens_llm_tokens_total",
        "tacticlens_llm_cost_usd_total",
    ):
        assert name in text, name


def test_prometheus_reads_the_service_and_grafana_reads_prometheus() -> None:
    config = read("prometheus/prometheus.yml")
    (job,) = [job for job in config["scrape_configs"] if job["job_name"] == "tacticlens-ai"]
    assert job["static_configs"] == [{"targets": ["ai:8000"]}]
    assert config["rule_files"] == ["alerts.yml"]

    (source,) = read("grafana/provisioning/datasources/prometheus.yml")["datasources"]
    assert source["url"] == "http://prometheus:9090"
    asked = set(re.findall(r'"type": "prometheus",\s*"uid": "([^"]+)"', json.dumps(dashboard())))
    assert asked == {source["uid"]}
