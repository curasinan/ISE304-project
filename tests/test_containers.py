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
from tacticlens_ai.api.assistant import router as assistant_router
from tacticlens_ai.api.errors import ErrorBody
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
FRONTEND_DOCKERFILE = (OPS / "frontend/Dockerfile").read_text("utf-8")
# Without the comments: a setting that is only a comment does nothing.
PROXY = re.sub(r"#.*", "", (OPS / "frontend/nginx.conf").read_text("utf-8"))
BUILT_HERE = {"ai", "frontend", "backend"}


def read(path: str) -> Any:
    return yaml.safe_load((OPS / path).read_text("utf-8"))


# --- docker-compose.yml -----------------------------------------------------------------


def test_one_file_names_the_containers_of_the_whole_system() -> None:
    # FR-46: backend, frontend, database and job queue; the rest belongs to the AI layer.
    parts = {"backend", "frontend", "db", "redis"}
    assert set(SERVICES) == parts | {"ai", "ollama", "ollama-pull", "prometheus", "grafana"}


def test_everything_but_the_backend_starts_with_one_command() -> None:
    # A service without a profile starts with "docker compose up". There is no backend/ yet,
    # and a folder that is missing would stop the start of all the others.
    waiting = {name for name, service in SERVICES.items() if "profiles" in service}
    assert waiting == {"backend"}
    assert SERVICES["backend"]["profiles"] == ["backend"]
    for name in SERVICES.keys() - waiting:
        assert "backend" not in SERVICES[name].get("depends_on", {}), name


def test_every_image_has_a_fixed_version() -> None:
    images = [service["image"] for name, service in SERVICES.items() if name not in BUILT_HERE]
    images += re.findall(r"^FROM (\S+)", DOCKERFILE + FRONTEND_DOCKERFILE, re.MULTILINE)
    for image in images:
        _, _, tag = image.partition(":")
        assert re.match(r"v?\d+\.\d+", tag), image


def test_the_check_script_looks_for_the_ports_inside_the_containers() -> None:
    inside = {
        name: int(port.rpartition(":")[2])
        for name, service in SERVICES.items()
        for port in service.get("ports", [])
        if name not in {"db", "redis"}  # they speak no HTTP; Docker looks at their health
    }
    assert inside == check_stack.PORTS


def test_nothing_is_published_beyond_this_computer() -> None:
    published = {name: service.get("ports", []) for name, service in SERVICES.items()}
    for name, ports in published.items():
        for port in ports:
            # A port without an address would be open to the whole network, and Docker
            # goes around the firewall of the computer.
            assert port.startswith("127.0.0.1:"), (name, port)
    # Ollama has no login at all, and the browser reaches the backend through the frontend.
    assert {name for name, ports in published.items() if not ports} == {
        "backend",
        "ollama",
        "ollama-pull",
    }


def test_it_starts_without_an_env_file() -> None:
    assert SERVICES["ai"]["env_file"] == [{"path": ".env", "required": False}]
    # Only the service gets the keys.
    assert all("env_file" not in s for name, s in SERVICES.items() if name != "ai")
    # Compose replaces a variable without a default by nothing, or stops with ":?".
    # ":+" says on purpose what happens when it is set, and that nothing does otherwise.
    variables = re.findall(r"\$\{(\w+)([^}]*)\}", json.dumps(SERVICES))
    assert [name for name, default in variables if not re.match(r":[-+].", default)] == []


def test_the_backend_finds_the_database_and_the_queue() -> None:
    database, backend = SERVICES["db"], SERVICES["backend"]
    values = database["environment"]
    login = f"{values['POSTGRES_USER']}:{values['POSTGRES_PASSWORD']}"
    assert backend["environment"] == {
        "DATABASE_URL": f"postgresql://{login}@db:5432/{values['POSTGRES_DB']}",
        "REDIS_URL": "redis://redis:6379/0",
    }
    # It starts when both can answer, not when their containers exist.
    assert backend["depends_on"] == {
        "db": {"condition": "service_healthy"},
        "redis": {"condition": "service_healthy"},
    }
    # While PostgreSQL prepares a new database it answers on its socket only. A check without
    # an address would call it ready, and then it starts again.
    assert "-h 127.0.0.1" in " ".join(database["healthcheck"]["test"])


def test_the_data_of_the_team_outlive_the_containers() -> None:
    # PostgreSQL 18 keeps its data one folder higher than older versions did.
    assert SERVICES["db"]["image"].startswith("postgres:18.")
    assert SERVICES["db"]["volumes"] == ["db:/var/lib/postgresql"]
    assert SERVICES["redis"]["volumes"] == ["redis:/data"]
    assert SERVICES["redis"]["command"] == ["redis-server", "--appendonly", "yes"]
    assert {"db", "redis", "usage"} <= set(COMPOSE["volumes"])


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


# --- the images -------------------------------------------------------------------------


def ignore_rules(path: str) -> tuple[set[str], set[str]]:
    """The names that a ``.dockerignore`` lets in, and the ones it leaves out again."""
    lines = (ROOT / path).read_text("utf-8").splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]
    # Everything is left out, .env and the PDFs too, and then a few names are let in.
    assert rules[0] == "*"
    return {r[1:] for r in rules if r.startswith("!")}, {r for r in rules[1:] if r[0] != "!"}


def test_only_named_files_reach_the_build() -> None:
    let_in, _ = ignore_rules(".dockerignore")
    assert let_in == {"pyproject.toml", "uv.lock", "README.md", "src", "config"}


def test_only_the_frontend_reaches_the_build_of_the_frontend() -> None:
    build = SERVICES["frontend"]["build"]
    assert (build["context"], build["dockerfile"]) == (".", "ops/frontend/Dockerfile")
    # Docker looks for the rules of one Dockerfile under exactly this name.
    let_in, left_out = ignore_rules("ops/frontend/Dockerfile.dockerignore")
    assert let_in == {"frontend", "ops/frontend/nginx.conf"}
    # Packages for another system, an old build, and settings that Vite would build in.
    assert left_out == {"frontend/node_modules", "frontend/dist", "frontend/.env*"}


def test_the_frontend_shows_sample_data_until_there_is_a_backend() -> None:
    args = SERVICES["frontend"]["build"]["args"]
    # Without it nobody could log in. The variable is described in frontend/README.md.
    assert args["VITE_ENABLE_MOCKS"] == "${TACTICLENS_SAMPLE_API:-true}"
    # Its chat page can ask the real assistant while all other data are samples.
    assert args["VITE_MOCK_ASSISTANT"] == "${TACTICLENS_SAMPLE_ANSWERS:-true}"


def test_the_admin_panel_links_to_the_dashboards() -> None:
    args = SERVICES["frontend"]["build"]["args"]
    # The address at which the browser finds Grafana, also when the port was changed.
    (port,) = SERVICES["grafana"]["ports"]
    outside = port.removeprefix("127.0.0.1:").removesuffix(":3000")
    assert args["VITE_GRAFANA_URL"] == f"http://localhost:{outside}"
    # Without keys there are no traces, and the page then says "Not connected yet".
    region = "${LANGFUSE_BASE_URL:-https://cloud.langfuse.com}"
    assert args["VITE_LANGFUSE_URL"] == f"${{LANGFUSE_PUBLIC_KEY:+{region}}}"


def test_the_build_of_the_frontend_takes_every_setting_from_the_compose_file() -> None:
    # Vite reads them while it builds; Docker drops one that the Dockerfile does not name.
    before_the_build, _, _ = FRONTEND_DOCKERFILE.partition("RUN npm run build")
    for name in SERVICES["frontend"]["build"]["args"]:
        assert re.search(rf"^ARG {name}\b", before_the_build, re.MULTILINE), name


def test_the_service_does_not_run_as_root() -> None:
    last_stage = DOCKERFILE.rpartition("\nFROM ")[2]
    assert re.search(r"^USER (?!root|0\b)\S+", last_stage, re.MULTILINE)


def test_a_container_that_is_open_to_the_browser_can_change_nothing() -> None:
    for name in ("ai", "frontend"):
        assert SERVICES[name]["read_only"] is True, name
        assert SERVICES[name]["cap_drop"] == ["ALL"], name
        assert SERVICES[name]["security_opt"] == ["no-new-privileges:true"], name
    # This image of nginx runs without root and listens on 8080.
    assert re.search(r"^FROM nginxinc/nginx-unprivileged:", FRONTEND_DOCKERFILE, re.MULTILINE)


# --- the address for the browser --------------------------------------------------------


def location(path: str) -> str:
    """The block of ``ops/frontend/nginx.conf`` for a path."""
    (block,) = re.findall(
        rf"^    location {re.escape(path)} \{{\n(.*?)^    \}}", PROXY, re.M | re.S
    )
    return block


def test_the_browser_reaches_the_assistant_and_nothing_else_of_the_service() -> None:
    # /metrics tells the cost and the traffic of all teams.
    assert PROXY.count("ai:8000") == 1
    assert "ai:8000" in location("/assistant/")
    # The path goes on as it is: a client asks for the address that the service knows.
    assert "rewrite" not in PROXY
    assert all(route.path.startswith("/assistant/") for route in assistant_router.routes)


def test_the_proxy_waits_as_long_as_the_longest_answer() -> None:
    # docs/contracts.md, section 5: almost 14 minutes. The default of nginx is one.
    assert "proxy_read_timeout 15m;" in location("/assistant/")


def test_a_file_that_is_too_large_is_refused_by_the_backend_and_not_by_the_proxy() -> None:
    # FR-07: at most 50 MB, and the message has to say what is wrong. The form around the file
    # needs some room as well.
    (limit,) = re.findall(r"client_max_body_size (\d+)m;", location("/api/"))
    assert 50 < int(limit) <= 64


def test_the_proxy_starts_without_the_backend() -> None:
    # nginx looks up a name in proxy_pass when it starts, and ends when it does not exist. A
    # name in a variable is looked up at every request, by the name server of Docker.
    assert "resolver 127.0.0.11 " in PROXY
    targets = re.findall(r"proxy_pass (\S+);", PROXY)
    assert len(targets) == 2
    assert all(re.fullmatch(r"http://\$\w+", target) for target in targets)


def test_a_redirect_leads_to_the_address_that_the_browser_has_asked() -> None:
    # Inside the containers the names and the ports are others. The backend builds its
    # redirects from the header Host, and nginx its own from the port that it listens on.
    assert "proxy_set_header Host $http_host;" in PROXY
    assert "absolute_redirect off;" in PROXY
    # A location with a header of its own for the service loses the one above it.
    assert PROXY.count("proxy_set_header") == 1


def test_a_new_build_reaches_the_browser() -> None:
    # The page names the files of its build, so it is asked for every time. The name of such
    # a file changes with its content; one that is gone is not answered with the page.
    assert "expires -1;" in location("/")
    assert "try_files $uri /index.html;" in location("/")
    assert "expires 1y;" in location("/assets/")
    assert "try_files $uri =404;" in location("/assets/")


def test_an_error_of_the_proxy_looks_like_every_other_error() -> None:
    replies = re.findall(r"return (\d+) '(.*)';", PROXY)
    assert {status for status, _ in replies} == {"413", "503"}
    for _, text in replies:
        assert ErrorBody.model_validate_json(text).model_dump() == json.loads(text)
    # Without the "=" nginx sends the text with its own status, 502.
    assert re.findall(r"error_page (.*);", PROXY) == [
        "413 = @too_large",
        "502 504 = @unavailable",
    ]


def test_no_token_in_an_address_is_written_down() -> None:
    # /invitations/<token> and /reset-password/<token> are pages of the web client.
    assert re.findall(r"access_log .*;", PROXY) == ["access_log off;"]
    assert "add_header Referrer-Policy no-referrer always;" in PROXY
    # A location with a header of its own loses the ones above it.
    assert all("add_header" not in location(p) for p in ("/assistant/", "/api/", "/", "/assets/"))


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
