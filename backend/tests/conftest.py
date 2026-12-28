"""The tests use SQLite in memory. TEST_DATABASE_URL runs them on an empty PostgreSQL database."""

import os
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import Base
from app.seed import seed
from app.settings import Settings

PASSWORD = "tacticlens1"


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        database_url=os.environ.get("TEST_DATABASE_URL", "sqlite://"),
        jwt_secret="a-secret-that-only-the-tests-use-0123456789",
        web_url="https://web.test/",
        redis_url="redis://queue.test/0",
    )


@pytest.fixture
def app(settings):
    app = create_app(settings)
    config = Config("alembic.ini")
    with app.state.engine.connect() as connection:
        # The tables come from the migrations, so every test checks them too.
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        connection.commit()
    yield app
    with app.state.engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    app.state.engine.dispose()


@pytest.fixture
def db(app):
    with Session(app.state.engine) as session:
        yield session


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def mails(monkeypatch):
    """Every e-mail that would have been sent, with the token of its link."""
    sent = []

    def keep(_settings, to, subject, text, link):
        sent.append(SimpleNamespace(to=to, text=text, link=link, token=link.rsplit("/", 1)[1]))

    monkeypatch.setattr("app.routers.auth.send_link", keep)
    monkeypatch.setattr("app.routers.teams.send_link", keep)
    return sent


@pytest.fixture
def api(client):
    return Api(client)


@pytest.fixture
def demo(db, api):
    """The demo data, and a signed-in client for each role."""
    assert seed(db, PASSWORD)
    return SimpleNamespace(
        coach=api.sign_in("murat.kaya@itu.edu.tr"),
        analyst=api.sign_in("selin.ates@itu.edu.tr"),
        player=api.sign_in("can.aydin@itu.edu.tr"),
        stranger=api.sign_in("elif.demir@example.com"),
    )


class Api:
    def __init__(self, client):
        self.client = client

    def register(self, email, password=PASSWORD, name="QA Tester", **more):
        body = {"name": name, "email": email, "password": password, **more}
        return self.client.post("/api/auth/register", json=body)

    def log_in(self, email, password=PASSWORD):
        return self.client.post("/api/auth/token", data={"username": email, "password": password})

    def sign_in(self, email, password=PASSWORD):
        response = self.log_in(email, password)
        assert response.status_code == 200, response.text
        return As(self.client, response.json()["access_token"])

    def new_user(self, email):
        assert self.register(email).status_code == 201
        return self.sign_in(email)


class As:
    """Sends every request with the token of one user."""

    def __init__(self, client, token):
        self.client, self.token = client, token

    def __getattr__(self, method):
        def send(path, **kwargs):
            headers = {"Authorization": f"Bearer {self.token}"}
            return getattr(self.client, method)(f"/api{path}", headers=headers, **kwargs)

        return send


def error(response, status, code, field=None):
    assert response.status_code == status, response.text
    body = response.json()
    assert body.pop("message")
    assert body == ({"code": code, "field": field} if field else {"code": code})
