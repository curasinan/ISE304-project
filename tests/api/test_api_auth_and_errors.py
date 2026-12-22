"""HTTP layer: bearer token check and the error envelope (GW-02; HTTP side of GW-06, 09, 10, 11)."""

import json
import logging
from typing import Annotated

import httpx
import pytest
from fastapi import Depends, FastAPI, HTTPException

from support.fake_llm import LOCAL, PRIMARY, Fail
from support.gateway_factory import Harness, ask, make_gateway
from tacticlens_ai.api.deps import require_auth
from tacticlens_ai.api.errors import install_error_handlers
from tacticlens_ai.auth import (
    AuthContext,
    InvalidCredentials,
    Membership,
    StaticTokenAuthProvider,
    build_auth_provider,
)
from tacticlens_ai.settings import Settings

GOOD_TOKEN = "unit-test-token-coach"  # noqa: S105
COACH = AuthContext(user_id="u-01", memberships=[Membership(team_id="t-01", role="coach")])


def make_app(h: Harness, tokens: dict[str, AuthContext] | None = None) -> FastAPI:
    """The real token check and error handlers around one route that calls the gateway."""
    app = FastAPI()
    install_error_handlers(app)
    app.state.auth_provider = StaticTokenAuthProvider(
        {GOOD_TOKEN: COACH} if tokens is None else tokens
    )

    @app.post("/probe")
    async def probe(
        ctx: Annotated[AuthContext, Depends(require_auth)], chars: int = 10, model: str = "primary"
    ) -> dict:
        request = ask(
            model=model,
            user_id=ctx.user_id,
            team_id=ctx.memberships[0].team_id,
            messages=[{"role": "user", "content": "x" * chars}],
        )
        result = await h.gateway.complete(request)
        return {"text": result.text, "user_id": ctx.user_id}

    @app.get("/broken")
    async def broken() -> dict:
        raise RuntimeError("database password is hunter2")

    @app.get("/members-only")
    async def members_only() -> dict:
        raise HTTPException(status_code=403)

    return app


def client_for(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def post(
    app: FastAPI, headers: dict[str, str] | None = None, **params: int | str
) -> httpx.Response:
    async with client_for(app) as client:
        return await client.post("/probe", headers=headers or {}, params=params)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_gw02_a_valid_token_reaches_the_gateway_as_that_user() -> None:
    h = make_gateway()

    response = await post(make_app(h), bearer(GOOD_TOKEN))

    assert response.status_code == 200
    assert response.json() == {"text": "answer", "user_id": "u-01"}
    assert len(h.client.calls) == 1


@pytest.mark.parametrize(
    "headers",
    [
        {},
        bearer("wrong-token"),
        bearer(GOOD_TOKEN + "x"),
        bearer(GOOD_TOKEN[:-1]),
        bearer(GOOD_TOKEN.upper()),
        {"Authorization": GOOD_TOKEN},
        {"Authorization": f"Basic {GOOD_TOKEN}"},
        {"Authorization": "Bearer "},
    ],
    ids=[
        "no header",
        "wrong",
        "too long",
        "too short",
        "other case",
        "no scheme",
        "basic",
        "empty",
    ],
)
async def test_gw02_invalid_credentials_get_401_and_no_model_is_called(
    headers: dict[str, str],
) -> None:
    h = make_gateway()

    response = await post(make_app(h), headers)

    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "invalid_credentials"
    assert body["error"]["message"]
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert h.client.calls == []
    assert await h.store.list_records() == []


async def test_gw02_the_error_does_not_repeat_the_token_that_was_sent() -> None:
    response = await post(make_app(make_gateway()), bearer("guessed-token-123"))

    assert "guessed-token-123" not in response.text


async def test_gw02_without_configured_tokens_every_request_is_refused() -> None:
    h = make_gateway()

    response = await post(make_app(h, tokens={}), bearer(""))
    other = await post(make_app(h, tokens={}), bearer(GOOD_TOKEN))

    assert (response.status_code, other.status_code) == (401, 401)


def test_gw02_an_empty_token_cannot_be_configured() -> None:
    with pytest.raises(ValueError, match="empty"):
        StaticTokenAuthProvider({"": COACH})


async def test_gw02_development_tokens_are_read_from_a_json_setting() -> None:
    provider = StaticTokenAuthProvider.from_json(
        '{"tok-a": {"user_id": "u-07", "teams": {"t-01": "coach", "t-02": "analyst"}},'
        ' "tok-b": {"user_id": "u-99", "is_admin": true}}'
    )

    coach = await provider.authenticate("tok-a")
    admin = await provider.authenticate("tok-b")

    assert coach.user_id == "u-07"
    assert [(m.team_id, m.role) for m in coach.memberships] == [
        ("t-01", "coach"),
        ("t-02", "analyst"),
    ]
    assert coach.is_admin is False
    assert (admin.user_id, admin.memberships, admin.is_admin) == ("u-99", (), True)


def test_gw02_a_broken_token_setting_is_reported_without_printing_its_content() -> None:
    with pytest.raises(ValueError, match="DEV_AUTH_TOKENS") as caught:
        StaticTokenAuthProvider.from_json('{"secret-token-value": {"user_id": 5')

    assert "secret-token-value" not in str(caught.value)
    # The parser's own error holds the whole text of the setting: it must not travel along.
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    "text",
    [
        '["tok"]',
        '"tok"',
        "null",
        '{"tok": "u-01"}',
        '{"tok": {}}',
        '{"tok": {"user_id": 5}}',
        # an identity nobody can use: every request with it would fail inside the service
        '{"tok": {"user_id": ""}}',
        '{"tok": {"user_id": "u-01", "teams": {"": "coach"}}}',
        '{"tok": {"user_id": "u-01", "teams": {"t-01": ""}}}',
        # the same token twice: the second entry would silently replace the first
        '{"tok": {"user_id": "u-01"}, "tok": {"user_id": "u-02", "is_admin": true}}',
        # a token that cannot be sent in an HTTP header as it is written here
        '{"t\u00f6k\u00e9n": {"user_id": "u-01"}}',
        '{"two words": {"user_id": "u-01"}}',
    ],
)
def test_gw02_a_token_setting_of_the_wrong_shape_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="DEV_AUTH_TOKENS"):
        StaticTokenAuthProvider.from_json(text)


async def test_gw09_a_used_up_quota_is_http_402_with_the_gateways_message() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 0, updated_by="admin-1")

    response = await post(make_app(h), bearer(GOOD_TOKEN))

    assert response.status_code == 402
    error = response.json()["error"]
    assert error["code"] == "quota_exceeded"
    assert "monthly AI cost quota" in error["message"]
    assert "administrator" in error["message"]


async def test_gw06_input_that_is_too_long_is_http_413() -> None:
    h = make_gateway()

    response = await post(make_app(h), bearer(GOOD_TOKEN), chars=2001)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "input_too_large"
    assert "2000" in response.json()["error"]["message"]


async def test_gw10_when_all_models_fail_the_client_gets_http_503_and_no_answer() -> None:
    h = make_gateway({PRIMARY: Fail("server_error"), LOCAL: Fail("connection")})

    response = await post(make_app(h), bearer(GOOD_TOKEN))

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "all_models_failed"
    assert "text" not in body
    # Which provider failed and how is for the log, not for the client.
    assert "anthropic" not in response.text
    assert "ollama" not in response.text


async def test_gw11_a_request_the_provider_rejects_is_http_502() -> None:
    h = make_gateway({PRIMARY: Fail("bad_request")})

    response = await post(make_app(h), bearer(GOOD_TOKEN))

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "provider_rejected"


async def test_gw02_a_request_that_fails_validation_uses_the_same_error_envelope() -> None:
    async with client_for(make_app(make_gateway())) as client:
        response = await client.post("/probe", headers=bearer(GOOD_TOKEN), params={"chars": "many"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert "chars" in response.json()["error"]["message"]
    assert "many" not in response.text  # where the problem is, never the value that was sent


async def test_gw02_an_unexpected_failure_is_http_500_without_internal_details() -> None:
    async with client_for(make_app(make_gateway())) as client:
        response = await client.get("/broken")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "The request could not be processed."}
    }
    assert "hunter2" not in response.text


async def test_gw02_an_unknown_path_uses_the_error_envelope_too() -> None:
    async with client_for(make_app(make_gateway())) as client:
        response = await client.get("/nowhere")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_gw01_an_unknown_model_alias_is_http_422() -> None:
    h = make_gateway()

    response = await post(make_app(h), bearer(GOOD_TOKEN), model="claude-opus")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert h.client.calls == []


async def test_gw02_an_unexpected_failure_is_written_to_the_log_with_its_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR, logger="tacticlens_ai.api"):
        async with client_for(make_app(make_gateway())) as client:
            await client.get("/broken")

    (record,) = [r for r in caplog.records if r.name.startswith("tacticlens_ai.api")]
    assert "/broken" in record.getMessage()
    assert record.exc_info is not None
    assert isinstance(record.exc_info[1], RuntimeError)


async def test_gw10_which_models_failed_is_written_to_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = make_gateway({PRIMARY: Fail("server_error"), LOCAL: Fail("connection")})

    with caplog.at_level(logging.ERROR, logger="tacticlens_ai.api"):
        await post(make_app(h), bearer(GOOD_TOKEN))

    (record,) = [r for r in caplog.records if r.name.startswith("tacticlens_ai.api")]
    for expected in (PRIMARY, "server_error", LOCAL, "connection"):
        assert expected in record.getMessage()


async def test_gw02_without_the_token_setting_no_token_is_accepted() -> None:
    provider = build_auth_provider(Settings(_env_file=None))

    with pytest.raises(InvalidCredentials):
        await provider.authenticate(GOOD_TOKEN)


async def test_gw02_the_token_setting_becomes_the_token_table() -> None:
    setting = json.dumps({GOOD_TOKEN: {"user_id": "u-01", "teams": {"t-01": "coach"}}})

    provider = build_auth_provider(Settings(_env_file=None, DEV_AUTH_TOKENS=setting))

    assert await provider.authenticate(GOOD_TOKEN) == COACH


async def test_gw02_an_identity_cannot_be_changed_by_the_code_that_receives_it() -> None:
    # Every request with one token receives the same object.
    provider = StaticTokenAuthProvider({GOOD_TOKEN: COACH})

    context = await provider.authenticate(GOOD_TOKEN)

    assert isinstance(context.memberships, tuple)


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [("GET", "/members-only", 403, "forbidden"), ("GET", "/probe", 405, "not_allowed")],
)
async def test_gw02_refusals_of_the_web_framework_use_the_error_envelope_with_their_own_code(
    method: str, path: str, status: int, code: str
) -> None:
    async with client_for(make_app(make_gateway())) as client:
        response = await client.request(method, path)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
