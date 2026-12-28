"""The files of the deployment to a server (FR-47), as far as they can be checked here.

That a merge to ``main`` reaches the public address needs a real server and a real run.
"""

import re
import shlex
import ssl
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

import check_public

ROOT = Path(__file__).parents[1]
BASE: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
CLOUD: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.cloud.yml").read_text("utf-8"))
# Without the comments: a setting that is only a comment does nothing.
CADDY = re.sub(r"#.*", "", (ROOT / "ops/caddy/Caddyfile").read_text("utf-8"))
SCRIPT = (ROOT / "scripts/deploy.sh").read_text("utf-8")
WORKFLOW_TEXT = (ROOT / ".github/workflows/ai-deploy.yml").read_text("utf-8")
# BaseLoader: YAML 1.1 would read the key "on" as true.
WORKFLOW: dict[str, Any] = yaml.load(WORKFLOW_TEXT, Loader=yaml.BaseLoader)  # noqa: S506
(JOB,) = WORKFLOW["jobs"].values()
RUNS = [step.get("run", "") for step in JOB["steps"]]


# --- the server ---------------------------------------------------------------------------


def test_the_server_adds_one_container_and_changes_no_other() -> None:
    assert set(CLOUD["services"]) == {"caddy"}
    assert re.fullmatch(r"caddy:\d+\.\d+\.\d+-alpine", CLOUD["services"]["caddy"]["image"])


def test_only_the_proxy_is_open_to_the_internet() -> None:
    # Every port of docker-compose.yml stays on 127.0.0.1 (tests/test_containers.py).
    assert CLOUD["services"]["caddy"]["ports"] == ["80:80", "443:443"]


def test_the_proxy_passes_everything_to_the_frontend_and_to_nothing_else() -> None:
    # The frontend decides what the browser reaches; it keeps /metrics inside.
    assert re.findall(r"reverse_proxy (\S+)", CADDY) == ["frontend:8080"]
    for name in ("ai:", "backend:", "grafana:", "prometheus:", "ollama:", "db:", "redis:"):
        assert name not in CADDY, name


def test_the_proxy_serves_the_address_of_the_links_in_the_mails() -> None:
    # One variable for both: the certificate is for the address that the backend names.
    assert "{$TACTICLENS_WEB_URL}" in CADDY
    address = CLOUD["services"]["caddy"]["environment"]["TACTICLENS_WEB_URL"]
    # Without it Caddy would serve nothing, and say so only in its log.
    assert address.startswith("${TACTICLENS_WEB_URL:?")


def test_the_outer_proxy_is_not_stricter_than_the_inner_one() -> None:
    # ops/frontend/nginx.conf: 60 MB for an upload, 15 minutes for an answer.
    assert "max_size 60MiB" in CADDY
    assert "response_header_timeout 15m" in CADDY


def test_the_certificates_outlive_the_container() -> None:
    # A new certificate at every start would run into the limit of the authority.
    volumes = CLOUD["services"]["caddy"]["volumes"]
    assert "caddy-data:/data" in volumes
    assert "./ops/caddy/Caddyfile:/etc/caddy/Caddyfile:ro" in volumes
    assert "caddy-data" in CLOUD["volumes"]


def test_the_proxy_can_change_nothing_but_its_certificates() -> None:
    caddy = CLOUD["services"]["caddy"]
    assert caddy["read_only"] is True
    assert caddy["cap_drop"] == ["ALL"]
    assert caddy["cap_add"] == ["NET_BIND_SERVICE"]  # the ports 80 and 443
    assert caddy["security_opt"] == ["no-new-privileges:true"]
    assert caddy["restart"] == "unless-stopped"
    assert "admin off" in CADDY


# --- the script on the server -------------------------------------------------------------


def compose_lines() -> list[list[str]]:
    lines = [line.strip() for line in SCRIPT.splitlines()]
    return [shlex.split(line) for line in lines if line.startswith("$compose ")]


def test_the_script_starts_every_container_but_the_large_model() -> None:
    (up,) = [line for line in compose_lines() if line[1] == "up" and "--build" in line]
    named = [word for word in up[2:] if not word.startswith("-") and not word.isdigit()]
    # A service that is not named here is never started on the server, and nobody notices.
    wanted = (set(BASE["services"]) - {"ollama", "ollama-pull"}) | {"caddy"}
    assert sorted(named) == sorted(wanted)
    assert {"--build", "--detach", "--wait"} <= set(up)
    assert 'compose="docker compose -f docker-compose.yml -f docker-compose.cloud.yml"' in SCRIPT


def test_the_script_deploys_only_a_commit_of_main() -> None:
    # The workflow can be started by hand, and the key could be used by hand too.
    assert 'if ! git merge-base --is-ancestor "$commit" origin/main; then' in SCRIPT
    assert SCRIPT.index("merge-base") < SCRIPT.index("git checkout --quiet")
    # A commit from before these files would leave the server without the file of Caddy.
    refusal = 'if ! git cat-file -e "$commit:docker-compose.cloud.yml"; then'
    assert SCRIPT.index(refusal) < SCRIPT.index("git checkout --quiet")


def test_the_script_fails_when_a_step_or_a_check_fails() -> None:
    assert "set -eu" in SCRIPT
    assert "||" not in SCRIPT
    assert "python3 scripts/check_stack.py --without-ollama" in SCRIPT
    assert SCRIPT.index("check_stack.py") > SCRIPT.rindex("$compose ")
    assert subprocess.run(["sh", "-n", ROOT / "scripts/deploy.sh"], check=False).returncode == 0  # noqa: S603, S607


def test_the_script_is_read_to_its_end_before_it_replaces_itself() -> None:
    # "git checkout" changes this file while the shell reads it.
    assert re.search(r"^main\(\) \{$", SCRIPT, re.MULTILINE)
    assert SCRIPT.rstrip().endswith('main "$@"')


def test_a_new_version_reaches_the_containers_that_read_files_of_the_repository() -> None:
    # docs/deploy.md: Docker does not notice that the files in ops/ have changed. The Caddyfile
    # is one of them, and nothing can ask Caddy to read it again ("admin off").
    lines = compose_lines()
    restart = lines.index(["$compose", "restart", "backend", "grafana", "caddy"])
    # The restart does not wait, and the checks after it have 90 seconds for everything.
    assert lines[restart + 1][:4] == ["$compose", "up", "--detach", "--wait"]
    assert lines[restart + 1][-3:] == ["backend", "grafana", "caddy"]
    assert "--build" not in lines[restart + 1]


# --- the workflow -------------------------------------------------------------------------


def test_main_is_deployed_after_every_merge_and_nothing_else_ever() -> None:
    assert WORKFLOW["on"] == {"push": {"branches": ["main"]}, "workflow_dispatch": ""}
    assert JOB["if"] == "${{ vars.DEPLOY_HOST != '' && github.ref == 'refs/heads/main' }}"


def test_without_a_server_the_workflow_does_nothing() -> None:
    # The owner switches the deployment on and off with one variable, without a merge.
    assert "vars.DEPLOY_HOST != ''" in JOB["if"]


def test_two_deployments_never_run_at_the_same_time_and_none_is_cut_off() -> None:
    assert WORKFLOW["concurrency"] == {"group": "ai-deploy", "cancel-in-progress": "false"}


def test_the_key_reaches_one_step_and_no_command_line() -> None:
    (step,) = [step for step in JOB["steps"] if "secrets." in str(step)]
    # In the text of a command the runner would write the value into the script.
    assert all("${{" not in run for run in RUNS)
    assert set(step["env"]) >= {"DEPLOY_SSH_KEY", "DEPLOY_KNOWN_HOSTS"}
    assert "secrets." not in str(WORKFLOW.get("env", "")) + str(JOB.get("env", ""))


def test_the_runner_speaks_only_to_the_server_it_knows() -> None:
    text = "\n".join(RUNS)
    assert "StrictHostKeyChecking=yes" in text
    assert "StrictHostKeyChecking=no" not in text
    assert "ssh-keyscan" not in text  # it would trust whoever answers
    assert "known_hosts" in text
    assert "ConnectTimeout=" in text  # a closed port fails in seconds


def test_the_runner_asks_the_script_of_the_server_for_the_commit_of_the_run() -> None:
    (line,) = [line for run in RUNS for line in run.splitlines() if "scripts/deploy.sh" in line]
    assert "$GITHUB_SHA" in line


def test_after_the_deployment_the_public_address_is_asked() -> None:
    (after,) = [index for index, run in enumerate(RUNS) if "check_public.py" in run]
    assert after > next(index for index, run in enumerate(RUNS) if "deploy.sh" in run)
    assert "continue-on-error" not in WORKFLOW_TEXT
    assert all("||" not in run for run in RUNS)


# --- the check of the public address ------------------------------------------------------

PAGE = '<!doctype html><html><body><div id="root"></div></body></html>'
REFUSAL = '{"code": "unauthenticated", "message": "Sign in first."}'


def server(**changed: tuple[int, str]) -> check_public.Ask:
    """A server that answers as the deployed system should, but for the changed addresses."""
    table = {
        "https GET /": (200, PAGE),
        "https GET /api/auth/me": (401, REFUSAL),
        "https POST /assistant/ask": (401, REFUSAL),
        "https GET /metrics": (200, PAGE),
        "https GET /api/metrics": (404, "{}"),
        "http GET /": (308, ""),
    } | {key.replace("_", " "): value for key, value in changed.items()}

    def ask(scheme: str, method: str, path: str) -> tuple[int, str]:
        return table[f"{scheme} {method} {path}"]

    return ask


def test_a_system_that_answers_as_it_should_passes() -> None:
    assert check_public.failures(server()) == []


@pytest.mark.parametrize(
    ("changed", "name"),
    [
        ({"https_GET_/": (502, "")}, "web client"),
        ({"https_GET_/api/auth/me": (502, "")}, "backend"),
        ({"https_POST_/assistant/ask": (503, "")}, "assistant"),
        ({"https_GET_/metrics": (200, "tacticlens_usage_store_up 1.0")}, "numbers"),
        ({"https_GET_/api/metrics": (200, "tacticlens_http_requests_total 3")}, "numbers"),
        ({"http_GET_/": (200, PAGE)}, "http://"),
        ({"http_GET_/": (0, "refused")}, "http://"),
    ],
)
def test_each_thing_that_is_wrong_is_named(changed: dict[str, tuple[int, str]], name: str) -> None:
    (failure,) = check_public.failures(server(**changed))
    assert name in failure


def test_the_certificate_is_checked_and_no_redirect_is_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class Answer:
        status = 308

        def read(self) -> bytes:
            return b""

    class Connection:
        def __init__(self, host: str, **options: Any) -> None:
            seen.update(options, host=host)

        def request(self, method: str, path: str, **options: Any) -> None:
            seen.update(method=method, path=path, body=options["body"])

        def getresponse(self) -> Answer:
            return Answer()

        def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(check_public.http.client, "HTTPSConnection", Connection)
    assert check_public.asker("example.org")("https", "POST", "/assistant/ask") == (308, "")
    assert seen["context"].verify_mode is ssl.CERT_REQUIRED
    assert seen["context"].check_hostname is True
    assert (seen["host"], seen["method"], seen["closed"]) == ("example.org", "POST", True)
    assert "question" in seen["body"]


def test_no_answer_is_status_zero_with_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    class Connection:
        def __init__(self, host: str, **options: Any) -> None:
            pass

        def request(self, method: str, path: str, **options: Any) -> None:
            raise ConnectionRefusedError("refused")

        def close(self) -> None:
            pass

    monkeypatch.setattr(check_public.http.client, "HTTPConnection", Connection)
    assert check_public.asker("example.org")("http", "GET", "/") == (0, "refused")


@pytest.mark.parametrize("address", ["http://example.org", "https://example.org/a", "example.org"])
def test_the_address_is_https_and_a_host_only(
    address: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_public.main([address]) == 2
    assert "https://" in capsys.readouterr().err


def test_the_result_is_printed_and_decides_the_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check_public, "PATIENCE_SECONDS", 0)
    monkeypatch.setattr(check_public, "asker", lambda host: server())
    assert check_public.main(["https://example.org/"]) == 0
    monkeypatch.setattr(check_public, "asker", lambda host: server(**{"https_GET_/": (502, "")}))
    assert check_public.main(["https://example.org"]) == 1
    assert "FAILED" in capsys.readouterr().out


def test_a_server_that_is_not_ready_yet_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    waits: list[float] = []
    states = iter([server(**{"https_GET_/": (0, "no certificate yet")}), server()])

    def ask(scheme: str, method: str, path: str) -> tuple[int, str]:
        if (scheme, path) == ("https", "/") and method == "GET":
            ask.now = next(states)  # type: ignore[attr-defined]
        return ask.now(scheme, method, path)  # type: ignore[attr-defined]

    monkeypatch.setattr(check_public, "asker", lambda host: ask)
    monkeypatch.setattr(check_public.time, "sleep", waits.append)
    assert check_public.main(["https://example.org"]) == 0
    assert waits == [5]
    assert "FAILED" not in capsys.readouterr().out
