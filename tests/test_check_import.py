"""scripts/check_import.py: one import through the running system, taken out again.

The containers are stood in for; that a job really gets through is what the build on GitHub shows.
"""

import io
import json
import subprocess
import urllib.error
import urllib.request
from email.message import Message
from typing import Any

import pytest

import check_import

TEMPLATE = "type,team\nshot,Home FC\n"
ME = {
    "memberships": [
        {"team_id": "another-team", "seasons": [{"season_id": "season-x"}]},
        {"team_id": "team-itu", "seasons": [{"season_id": "season-1"}]},
    ]
}
QUEUED = {"job_id": "job-1", "status": "queued", "match_id": None, "error_message": None}
RUNNING = {**QUEUED, "status": "running"}
DONE = {**QUEUED, "status": "succeeded", "match_id": "match-1"}
METRICS = {"teams": {"home": {"shots": 1}, "away": {"shots": 0}}}


class System:
    """What the addresses answer. A list is used up answer by answer, the last one stays."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.sent: dict[str, urllib.request.Request] = {}
        self.answers: dict[str, Any] = {
            "POST /api/auth/token": (200, {"access_token": "secret-token"}),
            "GET /api/auth/me": (200, ME),
            "GET /api/imports/template.csv": (200, TEMPLATE),
            "POST /api/imports/upload": (202, QUEUED),
            "GET /api/imports/job-1": [(200, QUEUED), (200, RUNNING), (200, DONE)],
            "GET /api/matches/match-1/metrics": (200, METRICS),
            "DELETE /api/matches/match-1": (204, ""),
        }

    def urlopen(self, request: urllib.request.Request, timeout: float) -> Any:
        assert request.full_url.startswith("http://127.0.0.1:18180/")
        name = f"{request.get_method()} {request.selector}"
        self.asked.append(name)
        self.sent[name] = request
        answer = self.answers[name]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "", Message(), io.BytesIO(data))
        return io.BytesIO(data)


@pytest.fixture
def system(monkeypatch: pytest.MonkeyPatch) -> System:
    system = System()
    monkeypatch.setattr(check_import, "published_port", lambda service: 18180)
    monkeypatch.setattr(check_import, "demo_password", lambda: "secret-password")
    monkeypatch.setattr(check_import.urllib.request, "urlopen", system.urlopen)
    monkeypatch.setattr(check_import.time, "sleep", lambda seconds: None)
    return system


def test_a_match_that_comes_in_is_taken_out_again(
    system: System, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_import.main() == 0

    assert system.asked[-2:] == ["GET /api/matches/match-1/metrics", "DELETE /api/matches/match-1"]
    assert system.asked.count("GET /api/imports/job-1") == 3
    printed = capsys.readouterr()
    assert "ok" in printed.out
    assert "secret" not in printed.out + printed.err


def test_the_upload_is_the_template_for_the_demo_team(system: System) -> None:
    check_import.main()

    login = system.sent["POST /api/auth/token"].data
    assert login == b"username=murat.kaya%40itu.edu.tr&password=secret-password"
    upload = system.sent["POST /api/imports/upload"]
    assert upload.get_header("Authorization") == "Bearer secret-token"
    message = Message()
    message["content-type"] = upload.get_header("Content-type")
    assert isinstance(upload.data, bytes)
    parts = upload.data.decode().split(f"--{message.get_param('boundary')}")
    fields = dict(part.strip("\r\n").split("\r\n\r\n", 1) for part in parts[1:-1])
    values = {head.split('name="')[1].split('"')[0]: body for head, body in fields.items()}
    assert values.pop("match_date")
    assert values == {
        "team_id": "team-itu",
        "season_id": "season-1",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "file": TEMPLATE.strip("\r\n"),
    }
    assert parts[-1] == "--\r\n"


@pytest.mark.parametrize(
    ("address", "answer", "named"),
    [
        # The worker does not take the job, or cannot store the match.
        ("GET /api/imports/job-1", (200, QUEUED), "still queued"),
        (
            "GET /api/imports/job-1",
            (200, {**QUEUED, "status": "failed", "error_message": "It took too long."}),
            "It took too long.",
        ),
        # The queue is away: the backend says so itself.
        ("POST /api/imports/upload", (503, {"code": "queue_unavailable"}), "queue_unavailable"),
        ("POST /api/auth/token", (401, {"code": "invalid_credentials"}), "invalid_credentials"),
        ("GET /api/auth/me", ConnectionRefusedError("refused"), "refused"),
        ("GET /api/auth/me", (200, {"memberships": []}), "team-itu"),
    ],
)
def test_an_import_that_does_not_get_through_is_a_failure(
    address: str,
    answer: Any,
    named: str,
    system: System,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(check_import, "PATIENCE_SECONDS", 0)
    system.answers[address] = answer

    assert check_import.main() == 1

    printed = capsys.readouterr().out
    assert printed.startswith("FAILED")
    assert named in printed
    assert "secret" not in printed
    assert not [name for name in system.asked if name.startswith("DELETE")]


def test_a_match_with_wrong_numbers_is_a_failure_and_is_taken_out_too(
    system: System, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = {"teams": {"home": {"shots": 0}, "away": {"shots": 0}}}
    system.answers["GET /api/matches/match-1/metrics"] = (200, empty)

    assert check_import.main() == 1
    assert "shots" in capsys.readouterr().out
    assert system.asked[-1] == "DELETE /api/matches/match-1"


def test_a_match_without_numbers_is_taken_out_too(
    system: System, capsys: pytest.CaptureFixture[str]
) -> None:
    system.answers["GET /api/matches/match-1/metrics"] = (500, {"code": "internal_error"})

    assert check_import.main() == 1
    assert "internal_error" in capsys.readouterr().out
    assert system.asked[-1] == "DELETE /api/matches/match-1"


@pytest.mark.parametrize(
    ("left", "asked"),
    [
        (
            {"code": "match_exists", "match_id": "match-0"},
            ["DELETE /api/matches/match-0", "POST /api/imports/upload"],
        ),
        ({"code": "import_running", "job_id": "job-1"}, []),
    ],
)
def test_what_a_run_that_gave_up_has_left_does_not_stop_the_next_one(
    left: dict[str, str], asked: list[str], system: System
) -> None:
    system.answers["POST /api/imports/upload"] = [(409, left), (202, QUEUED)]
    system.answers["DELETE /api/matches/match-0"] = (204, "")

    assert check_import.main() == 0

    first = system.asked.index("POST /api/imports/upload")
    assert system.asked[first + 1 :][: len(asked) + 1] == [*asked, "GET /api/imports/job-1"]
    assert system.asked[-1] == "DELETE /api/matches/match-1"


def test_another_conflict_is_a_failure(system: System, capsys: pytest.CaptureFixture[str]) -> None:
    system.answers["POST /api/imports/upload"] = (409, {"code": "something_else"})

    assert check_import.main() == 1
    assert "something_else" in capsys.readouterr().out


def test_a_match_that_stays_in_the_library_is_a_failure(
    system: System, capsys: pytest.CaptureFixture[str]
) -> None:
    system.answers["DELETE /api/matches/match-1"] = (403, {"code": "forbidden"})

    assert check_import.main() == 1
    assert "forbidden" in capsys.readouterr().out


# --- the running containers ---------------------------------------------------------------


@pytest.mark.parametrize(("code", "output"), [(1, ""), (0, "\n")])
def test_without_the_demo_accounts_it_says_what_is_missing(
    code: int, output: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def docker(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        assert command[-3:] == ["backend", "printenv", "DEMO_PASSWORD"]
        return subprocess.CompletedProcess(command, code, stdout=output)

    monkeypatch.setattr(check_import, "published_port", lambda service: 18180)
    monkeypatch.setattr(check_import.subprocess, "run", docker)

    assert check_import.main() == 2
    assert "DEMO_PASSWORD" in capsys.readouterr().err


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(2, "No such file or directory", "docker"),
        subprocess.CalledProcessError(1, ["docker"], stderr="Cannot connect to the Docker daemon"),
    ],
)
def test_without_docker_it_says_so(
    error: Exception, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def docker(*_: Any, **__: Any) -> None:
        raise error

    monkeypatch.setattr(check_import.subprocess, "run", docker)

    assert check_import.main() == 2
    assert "Docker" in capsys.readouterr().err


def test_without_the_web_client_nothing_is_asked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check_import, "published_port", lambda service: None)

    assert check_import.main() == 2
    assert "frontend" in capsys.readouterr().err
