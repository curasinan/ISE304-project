"""Let the running system import one match, as the demo coach would, and take it out again.

    docker compose up --build --detach
    python3 scripts/check_import.py

check_stack.py sees whether the container of the worker is healthy. This shows that a job gets
through: from the frontend and the backend over the queue to the worker and into the database. The
match is the template of the backend for an upload (FR-07), so nothing is downloaded.

It is made for the build on GitHub and needs the demo accounts (docs/deploy.md). It deletes the
match, but the team keeps the finished job in its list of imports and the players of the template.
A run that gives up leaves its job in the queue, and the match can still come in; the next run on
the same day takes it out.

Exit codes: 0 the match came in, 1 it did not, 2 the command cannot be run like this.
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date
from typing import Any
from urllib.parse import urlencode

from check_stack import ROOT, published_port

PATIENCE_SECONDS = 60  # a template takes about two seconds
COACH = "murat.kaya@itu.edu.tr"  # of the demo data
TEAM = "team-itu"
# The teams of the template. The first one has its only shot.
HOME, AWAY = "Home FC", "Away FC"
JSON, FORM = "application/json", "application/x-www-form-urlencoded"


class CannotRun(Exception):
    pass


class Failed(Exception):
    pass


class Refused(Failed):
    def __init__(self, request: str, status: int, text: str) -> None:
        super().__init__(f"{request} was answered with {status}: {text}")
        self.status, self.text = status, text


def demo_password() -> str:
    """The one that the running backend has. It is never printed."""
    done = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "printenv", "DEMO_PASSWORD"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    password = done.stdout.strip()
    if done.returncode or not password:
        raise CannotRun("The backend is not running, or it has no DEMO_PASSWORD (docs/deploy.md).")
    return password


class Api:
    """The API of the backend, on the address that a browser uses."""

    def __init__(self, port: int) -> None:
        self._url = f"http://127.0.0.1:{port}"
        self._headers: dict[str, str] = {}

    def log_in(self, password: str) -> None:
        form = urlencode({"username": COACH, "password": password}).encode()
        token = json.loads(self.ask("POST", "/api/auth/token", form, FORM))["access_token"]
        self._headers = {"Authorization": f"Bearer {token}"}

    def ask(self, method: str, path: str, data: bytes | None = None, kind: str = JSON) -> str:
        request = urllib.request.Request(  # noqa: S310
            self._url + path,
            data=data,
            headers={**self._headers, "Content-Type": kind},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310
                return answer.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            text = error.read().decode("utf-8", "replace")
            raise Refused(f"{method} {path}", error.code, text) from None
        except OSError as error:
            raise Failed(f"{method} {path} has no answer: {error}") from None

    def get(self, path: str) -> Any:
        return json.loads(self.ask("GET", path))


def _multipart(fields: dict[str, str], file: str) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = [f'name="{name}"\r\n\r\n{value}' for name, value in fields.items()]
    parts.append(f'name="file"; filename="template.csv"\r\nContent-Type: text/csv\r\n\r\n{file}')
    text = "".join(f"--{boundary}\r\nContent-Disposition: form-data; {p}\r\n" for p in parts)
    return f"{text}--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def _upload(api: Api) -> str:
    """Starts the import and returns the ID of its job."""
    teams = {team["team_id"]: team for team in api.get("/api/auth/me")["memberships"]}
    if TEAM not in teams or not teams[TEAM]["seasons"]:
        raise Failed(f"The demo coach has no season in the team {TEAM}.")
    fields = {
        "team_id": TEAM,
        "season_id": teams[TEAM]["seasons"][0]["season_id"],
        "home_team": HOME,
        "away_team": AWAY,
        "match_date": date.today().isoformat(),
    }
    upload = _multipart(fields, api.ask("GET", "/api/imports/template.csv"))
    try:
        job = api.ask("POST", "/api/imports/upload", *upload)
    except Refused as refused:
        if refused.status != 409:
            raise
        # A run that gave up has left its job or its match.
        left = json.loads(refused.text)
        if left["code"] == "import_running":
            return left["job_id"]
        if left["code"] != "match_exists":
            raise
        api.ask("DELETE", f"/api/matches/{left['match_id']}")
        job = api.ask("POST", "/api/imports/upload", *upload)
    return json.loads(job)["job_id"]


def _wait(api: Api, job_id: str) -> str:
    """Returns the ID of the match that the worker has stored."""
    deadline = time.monotonic() + PATIENCE_SECONDS
    while True:
        job = api.get(f"/api/imports/{job_id}")
        if job["status"] == "succeeded":
            return job["match_id"]
        if job["status"] == "failed":
            raise Failed(f"The import failed: {job['error_message']}")
        if time.monotonic() >= deadline:
            raise Failed(f"The import is still {job['status']} after {PATIENCE_SECONDS} seconds.")
        time.sleep(1)


def main() -> int:
    try:
        port = published_port("frontend")
        if port is None:
            raise CannotRun("The container frontend is not running.")
        api = Api(port)
        password = demo_password()
        try:
            api.log_in(password)
            match_id = _wait(api, _upload(api))
            try:
                shots = api.get(f"/api/matches/{match_id}/metrics")["teams"]["home"]["shots"]
            finally:
                api.ask("DELETE", f"/api/matches/{match_id}")
            if shots != 1:
                raise Failed(f"{HOME} has {shots} shots in the match, and 1 in the file.")
        except Failed as error:
            print(f"FAILED  {error}")
            return 1
    except CannotRun as error:
        print(error, file=sys.stderr)
        return 2
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Docker cannot be asked: {getattr(error, 'stderr', None) or error}", file=sys.stderr)
        return 2
    print("ok      the worker has imported a match, and its metrics are right")
    return 0


if __name__ == "__main__":
    sys.exit(main())
