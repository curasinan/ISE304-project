import smtplib

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.mail import send_link
from app.settings import Settings
from tests.conftest import error


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_errors_of_the_framework_have_the_same_format(client):
    error(client.get("/api/nothing-here"), 404, "not_found")
    error(client.delete("/api/health"), 405, "method_not_allowed")
    response = client.post("/api/auth/register", content="{", headers={"content-type": "text/json"})
    assert set(response.json()) >= {"code", "message"}


def test_an_unexpected_error_shows_no_details(app):
    @app.get("/api/broken")
    def broken():
        raise RuntimeError("secret detail")

    response = TestClient(app, raise_server_exceptions=False).get("/api/broken")
    error(response, 500, "internal_error")
    assert "secret" not in response.text


def test_settings():
    values = {"_env_file": None, "database_url": "postgresql://u:p@db/x"}
    assert Settings(**values, jwt_secret="x" * 32).database_url == "postgresql+psycopg://u:p@db/x"
    with pytest.raises(ValidationError):
        Settings(**values, jwt_secret="x" * 31)


class FakeSmtp:
    sent = None

    def __init__(self, *_args, **_kwargs):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        FakeSmtp.sent = self.calls

    def __getattr__(self, name):
        return lambda *args: self.calls.append((name, *args))


def test_mail_goes_over_an_encrypted_connection(monkeypatch, settings):
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    settings = settings.model_copy(
        update={"smtp_host": "smtp.test", "smtp_user": "me@web.test", "smtp_password": "p"}
    )
    send_link(settings, "you@web.test", "Hello", "Open this:", "https://web.test/x")
    assert [call[0] for call in FakeSmtp.sent] == ["starttls", "login", "send_message"]
    message = FakeSmtp.sent[2][1]
    assert (message["From"], message["To"]) == ("me@web.test", "you@web.test")
    assert "https://web.test/x" in message.get_content()


def test_a_mail_that_fails_is_logged(monkeypatch, settings, caplog):
    def refuse(*_args, **_kwargs):
        raise ConnectionRefusedError

    monkeypatch.setattr(smtplib, "SMTP", refuse)
    settings = settings.model_copy(update={"smtp_host": "smtp.test"})
    send_link(settings, "you@web.test", "Hello", "Open this:", "https://web.test/x")
    assert "E-mail not sent" in caplog.text


def test_links_are_logged_for_development_only(settings, caplog):
    settings = settings.model_copy(update={"log_email_links": True})
    send_link(settings, "you@web.test", "Hello", "Open this:", "https://web.test/x")
    assert "https://web.test/x" in caplog.text
