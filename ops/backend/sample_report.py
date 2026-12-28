"""The sample report of the demo data (FR-49): ``python -m sample_report``

docker-compose.yml runs it after ``app.seed``, before the backend answers anybody. It asks the
API of the backend inside this process, as the web client does for the demo coach: log in, look
whether the team has a report, make one, share it with the players. So the report is what a coach
gets, and nothing here depends on more than the API. It does nothing when the team has a report.
"""

import asyncio
import json
import os
from collections.abc import Awaitable, Callable, MutableMapping
from importlib import import_module
from typing import Any
from urllib.parse import urlencode

# From the demo data of the backend. Of the other two matches one has no xG and one a single shot.
COACH = "murat.kaya@itu.edu.tr"
TEAM = "team-itu"
MATCH = "match-kadikoy"

App = Callable[[MutableMapping[str, Any], Any, Any], Awaitable[None]]


class Refused(Exception):
    def __init__(self, method: str, path: str, status: int) -> None:
        super().__init__(f"{method} {path} was answered with {status}")
        self.status = status


async def ask(
    app: App,
    method: str,
    path: str,
    *,
    token: str | None = None,
    query: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    """One request to an ASGI application, without a server. Returns the JSON of the answer."""
    kind = "application/json" if form is None else "application/x-www-form-urlencoded"
    sent = b"" if body is None else json.dumps(body).encode()
    if form is not None:
        sent = urlencode(form).encode()
    headers = [(b"host", b"localhost"), (b"content-type", kind.encode())]
    headers.append((b"content-length", str(len(sent)).encode()))
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": urlencode(query or {}).encode(),
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 0),
        "server": ("localhost", 80),
    }
    status, answer = 0, b""

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": sent, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status, answer
        status = message.get("status", status)
        answer += message.get("body", b"")

    await app(scope, receive, send)
    if not 200 <= status < 300:
        raise Refused(method, path, status)
    return json.loads(answer)


async def make(app: App, password: str) -> str:
    login = {"username": COACH, "password": password}
    try:
        token = (await ask(app, "POST", "/api/auth/token", form=login))["access_token"]
    except Refused as refused:
        if refused.status != 401:
            raise
        # DEMO_PASSWORD counts only when the accounts are made.
        return "No sample report: DEMO_PASSWORD is not the password of the demo coach any more."
    if await ask(app, "GET", "/api/reports", token=token, query={"team_id": TEAM}):
        return "The demo team has a report already; nothing changed."
    wanted = {"type": "post_match", "team_id": TEAM, "match_id": MATCH}
    report = await ask(app, "POST", "/api/reports", token=token, body=wanted)
    path = f"/api/reports/{report['report_id']}"
    await ask(app, "PATCH", path, token=token, body={"shared_with_players": True})
    return "Sample report made."


def main() -> None:
    password = os.environ.get("DEMO_PASSWORD")
    if not password:
        print("No sample report: DEMO_PASSWORD is not set.")
        return
    try:
        print(asyncio.run(make(import_module("app.main").create_app(), password)))
    except Refused as refused:
        raise SystemExit(f"No sample report: {refused}.") from None


if __name__ == "__main__":
    main()
