import logging
from datetime import timedelta

import jwt
import pytest
from sqlalchemy import update

from app.models import PasswordResetToken, User, now
from tests.conftest import PASSWORD, As, error

EMAIL = "murat@example.com"


def test_registration_stores_only_a_salted_hash(api, db):
    assert api.register(" Murat@Example.com ").status_code == 201
    user = db.query(User).one()
    assert user.email == EMAIL
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash


@pytest.mark.parametrize(
    ("password", "status"),
    [("abcdef1", 422), ("abcdefghij", 422), ("12345678", 422), ("a1" * 65, 422), ("şğüıöç12", 201)],
)
def test_password_rule(api, password, status):
    response = api.register(EMAIL, password)
    assert response.status_code == status
    if status == 422:
        error(response, 422, "invalid_password", "password")


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "a b@c.de", "@c.de", ""])
def test_invalid_email(api, email):
    error(api.register(email), 422, "invalid_email", "email")


def test_an_address_registers_once_whatever_its_case(api):
    api.register(EMAIL)
    error(api.register(EMAIL.upper()), 409, "email_in_use", "email")


def test_blank_name_is_refused_with_its_field(api):
    error(api.register(EMAIL, name="  "), 422, "invalid_input", "name")


def test_an_error_does_not_repeat_the_password(client):
    response = client.post("/api/auth/register", json={"email": EMAIL, "password": ["secret-1"]})
    assert response.status_code == 422
    assert "secret-1" not in response.text


def test_me(api):
    user = api.new_user(EMAIL).get("/auth/me").json()
    assert user.pop("user_id")
    assert user == {"name": "QA Tester", "email": EMAIL, "is_admin": False, "memberships": []}


def test_wrong_password_and_unknown_address_get_the_same_answer(api):
    api.register(EMAIL)
    wrong, unknown = api.log_in(EMAIL, "wrong-password1"), api.log_in("nobody@example.com")
    error(wrong, 401, "invalid_credentials")
    assert (unknown.status_code, unknown.json()) == (wrong.status_code, wrong.json())


def _token(settings, user_id, **changes):
    claims = {"sub": user_id, "ver": 0, "exp": now() + timedelta(minutes=5), **changes}
    secret = claims.pop("secret", settings.jwt_secret)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, secret, "HS256")


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": now() - timedelta(seconds=1)},
        {"exp": None},
        {"ver": 1},
        {"sub": "nobody"},
        {"secret": "another-secret-another-secret-another"},
    ],
    ids=["expired", "never expires", "old version", "unknown user", "wrong signature"],
)
def test_tokens_that_are_refused(api, client, db, settings, changes):
    api.register(EMAIL)
    user_id = db.query(User).one().user_id
    good = As(client, _token(settings, user_id))
    assert good.get("/auth/me").status_code == 200
    bad = As(client, _token(settings, **{"user_id": user_id, **changes}))
    error(bad.get("/auth/me"), 401, "invalid_token")


def test_no_token(client):
    error(client.get("/api/auth/me"), 401, "invalid_token")


def test_deactivation_ends_the_session_and_the_login(api, db):
    user = api.new_user(EMAIL)
    db.execute(update(User).values(is_active=False))
    db.commit()
    error(user.get("/auth/me"), 401, "invalid_token")
    error(api.log_in(EMAIL), 403, "account_deactivated")
    error(api.log_in(EMAIL, "wrong-password1"), 401, "invalid_credentials")


def reset(client, token, password="new-password1"):
    body = {"token": token, "password": password}
    return client.post("/api/auth/reset-password", json=body)


def forgot(client, email=EMAIL):
    return client.post("/api/auth/forgot-password", json={"email": email})


def test_reset_works_once_and_ends_old_sessions(api, client, mails):
    old = api.new_user(EMAIL)
    assert forgot(client).status_code == 202
    assert forgot(client).status_code == 202
    first, second = mails
    assert first.to == EMAIL
    assert first.link == f"https://web.test/reset-password/{first.token}"

    error(reset(client, first.token, "short"), 422, "invalid_password", "password")
    assert reset(client, first.token).status_code == 204  # a wrong password did not use it up
    error(reset(client, first.token), 410, "invalid_reset_link")
    error(reset(client, second.token), 410, "invalid_reset_link")

    error(old.get("/auth/me"), 401, "invalid_token")
    error(api.log_in(EMAIL), 401, "invalid_credentials")
    assert api.log_in(EMAIL, "new-password1").status_code == 200


def test_expired_reset_link(api, client, db, mails):
    api.register(EMAIL)
    forgot(client)
    db.execute(update(PasswordResetToken).values(expires_at=now()))
    db.commit()
    error(reset(client, mails[0].token), 410, "invalid_reset_link")


def test_the_reset_token_is_stored_as_a_hash(api, client, db, mails):
    api.register(EMAIL)
    forgot(client)
    assert db.query(PasswordResetToken).one().token_hash != mails[0].token


def test_unknown_address_gets_the_same_answer_and_no_mail(api, client, mails):
    api.register(EMAIL)
    known, unknown = forgot(client), forgot(client, "nobody@example.com")
    assert (known.status_code, known.content) == (unknown.status_code, unknown.content)
    assert [m.to for m in mails] == [EMAIL]


def test_without_smtp_the_secret_link_is_not_logged(api, client, caplog):
    api.register(EMAIL)
    with caplog.at_level(logging.DEBUG, "tacticlens"):
        assert forgot(client).status_code == 202
    assert "SMTP_HOST is not set" in caplog.text
    assert "reset-password" not in caplog.text
