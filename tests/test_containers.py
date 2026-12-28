"""The files behind ``docker compose up``, as far as they can be checked without Docker.

That everything starts is scenario OB-05 and needs a real run.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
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
from tacticlens_ai.tools import load_metrics_provider
from tacticlens_ai.tools.backend import BackendMetricsProvider

ROOT = Path(__file__).parents[1]
OPS = ROOT / "ops"
COMPOSE: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
SERVICES: dict[str, Any] = COMPOSE["services"]
DOCKERFILE = (ROOT / "Dockerfile").read_text("utf-8")
FRONTEND_DOCKERFILE = (OPS / "frontend/Dockerfile").read_text("utf-8")
# Without the comments: a setting that is only a comment does nothing.
PROXY = re.sub(r"#.*", "", (OPS / "frontend/nginx.conf").read_text("utf-8"))
BUILT_HERE = {"ai", "frontend", "backend", "worker"}


def read(path: str) -> Any:
    return yaml.safe_load((OPS / path).read_text("utf-8"))


# --- docker-compose.yml -----------------------------------------------------------------


def test_one_file_names_the_containers_of_the_whole_system() -> None:
    # FR-46: backend, frontend, database and job queue; the rest belongs to the AI layer.
    parts = {"backend", "worker", "frontend", "db", "redis"}
    assert set(SERVICES) == parts | {"ai", "ollama", "ollama-pull", "prometheus", "grafana"}


def test_everything_starts_with_one_command() -> None:
    # A service with a profile is left out of "docker compose up".
    assert [name for name, service in SERVICES.items() if "profiles" in service] == []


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
        "worker",
        "ollama",
        "ollama-pull",
    }


def test_it_starts_without_an_env_file() -> None:
    # Each service gets its own secrets and not those of the other: the key for Claude is not
    # in the backend, and the key that signs the logins is not in the AI service.
    assert {name: s["env_file"] for name, s in SERVICES.items() if "env_file" in s} == {
        "ai": [{"path": ".env", "required": False}],
        "backend": [{"path": "backend/.env", "required": False}],
    }
    secrets = ("JWT_SECRET", "DEMO_PASSWORD", "SMTP_PASSWORD", "ANTHROPIC_API_KEY")
    named = [n for s in SERVICES.values() for n in s.get("environment", {}) if n in secrets]
    assert named == []
    # Compose replaces a variable without a default by nothing, or stops with ":?".
    # ":+" says on purpose what happens when it is set, and that nothing does otherwise.
    variables = re.findall(r"\$\{(\w+)([^}]*)\}", json.dumps(SERVICES))
    assert [name for name, default in variables if not re.match(r":[-+].", default)] == []


def address_of_the_database() -> str:
    values = SERVICES["db"]["environment"]
    login = f"{values['POSTGRES_USER']}:{values['POSTGRES_PASSWORD']}"
    return f"postgresql://{login}@db:5432/{values['POSTGRES_DB']}"


def test_the_backend_finds_the_database_and_the_queue() -> None:
    database, backend = SERVICES["db"], SERVICES["backend"]
    assert backend["environment"]["DATABASE_URL"] == address_of_the_database()
    assert backend["environment"]["REDIS_URL"] == "redis://redis:6379/0"
    # It starts when both can answer, not when their containers exist.
    assert backend["depends_on"] == {
        "db": {"condition": "service_healthy"},
        "redis": {"condition": "service_healthy"},
    }
    # While PostgreSQL prepares a new database it answers on its socket only. A check without
    # an address would call it ready, and then it starts again.
    assert "-h 127.0.0.1" in " ".join(database["healthcheck"]["test"])


def test_the_worker_runs_the_import_jobs_of_the_backend() -> None:
    # WBS-2.3: the same image, tables and queue; the jobs reach nobody without it.
    worker, backend = SERVICES["worker"], SERVICES["backend"]
    assert worker["image"] == backend["image"]
    for name in ("DATABASE_URL", "REDIS_URL"):
        assert worker["environment"][name] == backend["environment"][name]
    assert worker["command"][:4] == ["celery", "-A", "app.worker", "worker"]
    assert worker["depends_on"] == {"backend": {"condition": "service_healthy"}}
    # The check of the image asks for the API, which the worker does not have.
    assert "inspect ping" in worker["healthcheck"]["test"][-1]


def test_the_links_in_the_mails_lead_to_the_web_client() -> None:
    (port,) = SERVICES["frontend"]["ports"]
    outside = port.removeprefix("127.0.0.1:").removesuffix(":8080")
    address = f"${{TACTICLENS_WEB_URL:-http://localhost:{outside}}}"
    assert SERVICES["backend"]["environment"]["WEB_URL"] == address


def test_the_admin_panel_shows_the_limits_that_the_gateway_applies() -> None:
    # The backend shows them for a team without a quota and for all teams (UC-14); the gateway
    # reads them from config/models.toml, which the backend does not see.
    quota = load_gateway_config(ROOT / "config/models.toml").quota
    shown = SERVICES["backend"]["environment"]
    assert Decimal(shown["AI_DEFAULT_QUOTA_USD"]) == quota.default_team_monthly_usd
    assert Decimal(shown["AI_MONTHLY_BUDGET_USD"]) == quota.system_monthly_usd


def start_of_the_backend(folder: Path, **variables: str) -> tuple[int, list[str]]:
    """Run the command of the backend with stand-ins for its programs; the lines they wrote."""
    log = folder / "started.txt"
    log.write_text("", "utf-8")
    programs = {
        "alembic": 'echo "alembic $*" >> "$LOG"; exit "${MIGRATION:-0}"',
        "uvicorn": 'echo "uvicorn $* key=$JWT_SECRET" >> "$LOG"',
        "python": f'[ "$1" = -c ] && exec "{sys.executable}" "$@"; echo "python $*" >> "$LOG"\n'
        '[ "$2" != sample_report ] || exit "${REPORT:-0}"',
    }
    for name, script in programs.items():
        (folder / name).write_text(f"#!/bin/sh\n{script}\n", "utf-8")
        (folder / name).chmod(0o755)
    # Compose reads "$$" as one "$".
    command = [part.replace("$$", "$") for part in SERVICES["backend"]["command"]]
    path = f"{folder}{os.pathsep}{os.environ['PATH']}"
    done = subprocess.run(  # noqa: S603 - the command of docker-compose.yml
        command,
        env={"PATH": path, "LOG": str(log), **variables},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    # The key signs every login. What the container prints is kept in its log.
    key = log.read_text("utf-8").rpartition("key=")[2].strip()
    assert not key or key not in done.stdout + done.stderr
    return done.returncode, log.read_text("utf-8").splitlines()


SERVE = "uvicorn --factory monitored:create_app --host 0.0.0.0 --port 8000 --no-access-log key="
DEMO_DATA = ["alembic upgrade head", "python -m app.seed", "python -m sample_report"]


def test_the_backend_makes_its_tables_and_the_demo_data_before_it_answers(tmp_path: Path) -> None:
    # NFR-12, FR-49: accounts, matches and a report, as soon as the password is in backend/.env.
    key = "k" * 40
    code, lines = start_of_the_backend(tmp_path, JWT_SECRET=key, DEMO_PASSWORD="x")  # noqa: S106
    assert (code, lines) == (0, [*DEMO_DATA, SERVE + key])


def test_the_backend_starts_without_the_sample_report_too(tmp_path: Path) -> None:
    code, lines = start_of_the_backend(tmp_path, DEMO_PASSWORD="x", REPORT="1")  # noqa: S106
    assert (code, lines[:-1]) == (0, DEMO_DATA)
    assert lines[-1].startswith(SERVE)


def test_the_backend_finds_what_is_put_around_it() -> None:
    # Beside the backend and not in its folder: these files belong to this layer.
    backend = SERVICES["backend"]
    assert backend["volumes"] == ["./ops/backend:/opt/tacticlens:ro"]
    assert backend["environment"]["PYTHONPATH"] == "/opt/tacticlens"
    started = re.findall(r"-m (\w+)\s|--factory (\w+):", backend["command"][-1])
    ours = {f"{a or b}.py" for a, b in started}
    assert ours == {file.name for file in (OPS / "backend").glob("*.py")}


@pytest.mark.parametrize("empty", [{}, {"JWT_SECRET": "", "DEMO_PASSWORD": ""}])
def test_the_backend_starts_without_any_secret_and_never_with_a_known_one(
    tmp_path: Path, empty: dict[str, str]
) -> None:
    # The backend refuses a key of less than 32 characters. One that stands in this file would
    # let everybody sign a login as the administrator.
    starts = [start_of_the_backend(tmp_path, **empty) for _ in range(2)]
    keys = set()
    for code, lines in starts:
        assert (code, lines[:-1]) == (0, ["alembic upgrade head"])  # no demo accounts either
        assert lines[-1].startswith(SERVE)
        keys.add(lines[-1].removeprefix(SERVE))
    assert len(keys) == 2
    assert all(len(key) >= 32 for key in keys)


def test_the_backend_does_not_answer_with_tables_that_are_not_as_it_needs_them(
    tmp_path: Path,
) -> None:
    code, lines = start_of_the_backend(tmp_path, MIGRATION="1", DEMO_PASSWORD="x")  # noqa: S106
    assert (code, lines) == (1, ["alembic upgrade head"])


def test_the_service_asks_the_backend_and_shares_its_database() -> None:
    ai = SERVICES["ai"]
    assert ai["environment"]["TACTICLENS_BACKEND_URL"] == "http://backend:8000"
    assert ai["environment"]["TACTICLENS_DATABASE_URL"] == address_of_the_database()
    # The backend makes the tables. It is healthy after that, not as soon as it exists.
    assert ai["depends_on"] == {"backend": {"condition": "service_healthy"}}


def test_the_assistant_reads_the_metrics_of_the_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    # Without this setting it would answer from the sample data, whatever match is asked about.
    environment = SERVICES["ai"]["environment"]
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("TACTICLENS_BACKEND_URL", environment["TACTICLENS_BACKEND_URL"])

    provider = load_metrics_provider(environment["TACTICLENS_METRICS_PROVIDER"])

    assert isinstance(provider, BackendMetricsProvider)


def test_one_process_serves_all_questions() -> None:
    # What the questions in flight hold of a quota is kept in the process (usage/postgres.py).
    assert "--workers" not in DOCKERFILE + json.dumps(SERVICES["ai"])
    assert "WEB_CONCURRENCY" not in DOCKERFILE + json.dumps(SERVICES["ai"])
    assert not {"command", "deploy", "scale"} & SERVICES["ai"].keys()


def test_the_data_of_the_team_outlive_the_containers() -> None:
    # PostgreSQL 18 keeps its data one folder higher than older versions did.
    assert SERVICES["db"]["image"].startswith("postgres:18.")
    assert SERVICES["db"]["volumes"] == ["db:/var/lib/postgresql"]
    assert SERVICES["redis"]["volumes"] == ["redis:/data"]
    assert SERVICES["redis"]["command"] == ["redis-server", "--appendonly", "yes"]
    assert {"db", "redis"} <= set(COMPOSE["volumes"])
    # The usage records are in the database now. A second place would only look like one.
    assert "volumes" not in SERVICES["ai"]
    assert "VOLUME" not in DOCKERFILE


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


def test_the_frontend_shows_the_data_of_the_backend() -> None:
    args = SERVICES["frontend"]["build"]["args"]
    # The sample data inside the browser are still there for a look without any service.
    assert args["VITE_ENABLE_MOCKS"] == "${TACTICLENS_SAMPLE_API:-false}"
    # The real assistant knows no token of a sample account: every question would end with
    # 401, and the web client ends the session then.
    assert "MOCK_ASSISTANT" not in json.dumps(COMPOSE) + FRONTEND_DOCKERFILE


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
    for name in ("ai", "backend", "worker", "frontend"):
        assert SERVICES[name]["read_only"] is True, name
        assert SERVICES[name]["tmpfs"] == ["/tmp"], name  # noqa: S108
        assert SERVICES[name]["cap_drop"] == ["ALL"], name
        assert SERVICES[name]["security_opt"] == ["no-new-privileges:true"], name
        assert not {"user", "privileged", "cap_add"} & SERVICES[name].keys(), name
        assert SERVICES[name]["restart"] == "unless-stopped", name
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


def test_the_proxy_starts_before_the_services() -> None:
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
    # The backend would write down /api/invitations/<token>.
    assert "--no-access-log" in SERVICES["backend"]["command"][-1]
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


def dashboard(name: str) -> dict[str, Any]:
    return json.loads((OPS / f"grafana/dashboards/{name}.json").read_text("utf-8"))


DASHBOARDS = ("application", "ai-layer")


def test_every_dashboard_is_tested() -> None:
    files = {file.stem for file in (OPS / "grafana/dashboards").iterdir()}
    assert files == set(DASHBOARDS)


# The name of a series and its labels. A value can hold a brace: route="/api/teams/{team_id}".
SERIES = re.compile(r'(tacticlens_\w+)(?:\{((?:[^"}]|"[^"]*")*)\})?')


def assert_exported(expressions: list[str]) -> None:
    series = exported()
    assert expressions
    for expression in expressions:
        for name, labels in SERIES.findall(expression):
            assert name in series, (name, expression)
            # The backend has only those about its requests (tests/test_backend_monitoring.py).
            of_backend = 'job="tacticlens-backend"' in labels
            assert name.startswith("tacticlens_http_") or not of_backend, expression
            asked = set(re.findall(r'(\w+)\s*(?:=~|!~|!=|=)\s*"', labels)) - {"job"}
            assert asked <= series[name], (name, asked - series[name])
        # Labels that a sum is split by. "job" and "instance" come from Prometheus.
        used = set().union(*(series[n] for n in re.findall(r"tacticlens_\w+", expression)), ())
        for group in re.findall(r"\bby\s*\(([^)]*)\)", expression):
            assert {label.strip() for label in group.split(",")} <= used, expression


@pytest.mark.parametrize("name", DASHBOARDS)
def test_ob10_the_dashboard_asks_for_metrics_that_the_service_has(name: str) -> None:
    assert_exported(list(queries(dashboard(name))))


def test_ob10_a_query_about_http_requests_says_whose_they_are() -> None:
    # The backend and the AI service count them under the same names.
    asked = [q for name in DASHBOARDS for q in queries(dashboard(name))]
    asked += list(queries(read("prometheus/alerts.yml")))
    jobs = {job["job_name"] for job in read("prometheus/prometheus.yml")["scrape_configs"]}
    series = [labels for q in asked for name, labels in SERIES.findall(q) if "_http_" in name]
    assert series
    for labels in series:
        (job,) = re.findall(r'\bjob="([^"]+)"', labels) or [None]
        assert job in jobs, labels


@pytest.mark.parametrize("name", DASHBOARDS)
def test_ob10_no_event_falls_between_two_bars(name: str) -> None:
    # An increase needs two samples in its window. Windows as long as a bar leave out what
    # happens between the last sample of one bar and the first of the next.
    for query in queries(dashboard(name)):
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


def test_ob10_the_dashboard_of_the_application_shows_what_the_requirements_ask_for() -> None:
    # FR-48 and NFR-18: requests, errors and latency, also of the reads that NFR-04 is about.
    asked = [q for q in queries(dashboard("application")) if 'job="tacticlens-backend"' in q]
    text = "\n".join(asked)
    assert "tacticlens_http_requests_total" in text
    assert 'status=~"5.."' in text
    assert "tacticlens_http_request_duration_seconds_bucket" in text
    assert 'route="/api/matches/{match_id}/metrics"' in text


def test_grafana_opens_with_the_application_and_leads_to_the_ai_layer() -> None:
    # The page "Monitoring" of the web client links to Grafana as the application dashboard.
    home = SERVICES["grafana"]["environment"]["GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH"]
    assert home == "/var/lib/tacticlens/dashboards/application.json"
    assert dashboard("application")["uid"] != dashboard("ai-layer")["uid"]
    for name in DASHBOARDS:
        (link,) = dashboard(name)["links"]
        assert (link["type"], link["tags"]) == ("dashboards", dashboard(name)["tags"])


def test_ob10_the_dashboard_of_the_ai_layer_shows_what_the_requirements_ask_for() -> None:
    # FR-48 and NFR-18: requests, errors and latency; calls, latency, tokens and cost.
    text = "\n".join(queries(dashboard("ai-layer")))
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


def test_a_change_of_the_alerts_reaches_a_prometheus_that_runs_already() -> None:
    # Docker does not start a container anew because a file that it reads has changed. After a
    # "git pull" the old targets and alerts would stay until somebody thinks of it.
    assert "--config.auto-reload" in SERVICES["prometheus"]["command"]
    assert "./ops/prometheus:/etc/prometheus:ro" in SERVICES["prometheus"]["volumes"]


def test_prometheus_reads_both_services_and_grafana_reads_prometheus() -> None:
    config = read("prometheus/prometheus.yml")
    targets = {job["job_name"]: job["static_configs"] for job in config["scrape_configs"]}
    assert targets == {
        "tacticlens-ai": [{"targets": ["ai:8000"]}],
        "tacticlens-backend": [{"targets": ["backend:8000"]}],
    }
    assert config["rule_files"] == ["alerts.yml"]

    (source,) = read("grafana/provisioning/datasources/prometheus.yml")["datasources"]
    assert source["url"] == "http://prometheus:9090"
    for name in DASHBOARDS:
        text = json.dumps(dashboard(name))
        assert set(re.findall(r'"type": "prometheus",\s*"uid": "([^"]+)"', text)) == {source["uid"]}
