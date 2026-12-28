"""ops/backend/sample_report.py: the demo data hold a report as well (FR-49).

The backend is stood in for by an application with the same addresses.
"""

import sys
from types import ModuleType
from typing import Annotated, Any
from urllib.parse import parse_qsl

import pytest
from fastapi import FastAPI, Header, HTTPException, Request

import sample_report

PASSWORD = "demo-password-1"  # noqa: S105 - of the stand-in


class Backend:
    def __init__(self) -> None:
        self.reports: list[dict[str, Any]] = []
        self.matches = {"match-kadikoy"}
        self.password = PASSWORD

    def create_app(self) -> FastAPI:
        app = FastAPI()

        def check(authorization: str) -> None:
            if authorization != "Bearer the-token":
                raise HTTPException(401)

        @app.post("/api/auth/token")
        async def token(request: Request) -> dict[str, str]:
            # The packages of this layer have none that reads a form for FastAPI.
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            form = dict(parse_qsl((await request.body()).decode()))
            if form != {"username": "murat.kaya@itu.edu.tr", "password": self.password}:
                raise HTTPException(401)
            return {"access_token": "the-token", "token_type": "bearer"}

        @app.get("/api/reports")
        def reports(team_id: str, authorization: Annotated[str, Header()]) -> list[dict[str, Any]]:
            check(authorization)
            return [r for r in self.reports if r["team_id"] == team_id]

        @app.post("/api/reports", status_code=201)
        def create(body: dict[str, Any], authorization: Annotated[str, Header()]) -> dict[str, Any]:
            check(authorization)
            if body["match_id"] not in self.matches:
                raise HTTPException(404)
            report = {**body, "report_id": "r-1", "shared_with_players": False}
            self.reports.append(report)
            return report

        @app.patch("/api/reports/{report_id}")
        def share(
            report_id: str, body: dict[str, bool], authorization: Annotated[str, Header()]
        ) -> dict[str, Any]:
            check(authorization)
            (report,) = [r for r in self.reports if r["report_id"] == report_id]
            report.update(body)
            return report

        return app


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Backend:
    stand_in = Backend()
    package, main = ModuleType("app"), ModuleType("app.main")
    main.create_app = stand_in.create_app  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app", package)
    monkeypatch.setitem(sys.modules, "app.main", main)
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    return stand_in


def test_the_demo_team_gets_a_report_that_its_players_can_read(backend: Backend) -> None:
    sample_report.main()
    assert backend.reports == [
        {
            "report_id": "r-1",
            "type": "post_match",
            "team_id": "team-itu",
            "match_id": "match-kadikoy",
            "shared_with_players": True,
        }
    ]


def test_a_new_start_makes_no_second_one(backend: Backend) -> None:
    sample_report.main()
    sample_report.main()
    assert len(backend.reports) == 1


def test_a_report_of_the_team_is_left_as_it_is(backend: Backend) -> None:
    own = {"report_id": "r-9", "team_id": "team-itu", "shared_with_players": False}
    backend.reports.append(own.copy())
    sample_report.main()
    assert backend.reports == [own]


def test_an_account_with_another_password_is_no_error(
    backend: Backend, capsys: pytest.CaptureFixture[str]
) -> None:
    # DEMO_PASSWORD counts only when the accounts are made; it can be another one by now.
    backend.password = "changed-since-1"  # noqa: S105
    sample_report.main()
    assert backend.reports == []
    shown = capsys.readouterr().out
    assert "No sample report" in shown
    assert PASSWORD not in shown


def test_anything_else_that_goes_wrong_is_said_without_the_password(backend: Backend) -> None:
    backend.matches.clear()
    with pytest.raises(SystemExit) as end:
        sample_report.main()
    assert "404" in str(end.value)
    assert PASSWORD not in str(end.value)


def test_without_demo_accounts_there_is_nothing_to_do(
    backend: Backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEMO_PASSWORD")
    sample_report.main()
    assert backend.reports == []
