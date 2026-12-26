"""POST /assistant/ask over HTTP.

Scenarios AS-10, AS-11, AS-13, AS-14 and AS-18, and the HTTP side of AS-04,
AS-16 and AS-17.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from support.assistant_factory import (
    OWN_METRICS,
    QUESTION,
    Rig,
    asks_for,
    assistant_config,
    make_assistant,
    rows,
    says,
)
from support.fake_llm import LOCAL, PRIMARY, Fail
from support.gateway_factory import ONE_REQUEST
from support.metrics import ANALYST, COACH, MATCH, OUTSIDER, PLAYER, TEAM, SpyProvider
from tacticlens_ai.auth import StaticTokenAuthProvider
from tacticlens_ai.main import build_app
from tacticlens_ai.observability import Monitoring
from tacticlens_ai.observability.metrics import ServiceMetrics

GROUNDED = "Kartal SK pressed intensively: a PPDA of 9.8 with 54.3 % possession."
ANSWERS = [asks_for(OWN_METRICS), says(GROUNDED)]
COACH_TOKEN = "unit-test-token-coach"  # noqa: S105
TOKENS = {
    COACH_TOKEN: COACH,
    "unit-test-token-analyst": ANALYST,
    "unit-test-token-player": PLAYER,
    "unit-test-token-outsider": OUTSIDER,
}
BODY = {"team_id": TEAM, "match_id": MATCH, "question": QUESTION}


def make_app(rig: Rig) -> FastAPI:
    return build_app(
        auth_provider=StaticTokenAuthProvider(TOKENS),
        assistant=rig.service,
        gateway=rig.h.gateway,
        monitoring=Monitoring(metrics=ServiceMetrics((PRIMARY, LOCAL))),
    )


def answering(**changes: Any) -> Rig:
    return make_assistant({PRIMARY: list(ANSWERS)}, **changes)


async def post(
    rig: Rig, body: Any = None, *, token: str | None = COACH_TOKEN, **request: Any
) -> httpx.Response:
    headers = dict(request.pop("headers", {}))
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if "content" not in request:
        request["json"] = BODY if body is None else body
    transport = httpx.ASGITransport(app=make_app(rig), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post("/assistant/ask", headers=headers, **request)


def error_of(response: httpx.Response) -> str:
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    return body["error"]["code"]


def nothing_was_called(rig: Rig) -> bool:
    return rig.client.calls == [] and rig.provider.called("team_metrics") == []


# --- AS-10: the answer ------------------------------------------------------------


async def test_as10_an_authenticated_question_gets_the_answer_schema() -> None:
    rig = answering()

    response = await post(rig)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert set(body) == {
        "request_id",
        "answer",
        "status",
        "used_stats",
        "used_tools",
        "model",
        "fallback_used",
    }
    assert body["answer"] == GROUNDED
    assert body["status"] == "answered"
    assert body["used_tools"] == ["team_metrics"]
    assert [(s["id"], s["name"], s["value"], s["match_id"]) for s in body["used_stats"]] == [
        ("possession", "Possession", 54.3, MATCH),
        ("ppda", "PPDA", 9.8, MATCH),
    ]
    assert body["model"] == "claude-sonnet-5-6"
    assert body["fallback_used"] is False


async def test_as10_the_question_is_asked_as_the_user_of_the_token() -> None:
    rig = answering()

    response = await post(rig, token="unit-test-token-analyst")  # noqa: S106

    assert response.status_code == 200
    recorded = await rows(rig)
    assert {(r.team_id, r.user_id, r.purpose) for r in recorded} == {(TEAM, "u-02", "assistant")}
    assert {r.request_id for r in recorded} == {response.json()["request_id"]}
    assert all(ctx is ANALYST for _, _, ctx in rig.provider.calls)
    assert rig.calls()[0].messages[1] == {"role": "user", "content": QUESTION}


async def test_as10_spaces_around_the_question_and_the_ids_are_dropped() -> None:
    rig = answering()

    response = await post(
        rig, {"team_id": f" {TEAM} ", "match_id": f"{MATCH}\n", "question": f"  {QUESTION}\n"}
    )

    assert response.status_code == 200
    assert rig.calls()[0].messages[1]["content"] == QUESTION
    assert rig.provider.calls[0] == ("check_access", (MATCH, TEAM), COACH)


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ({"team_id": TEAM, "match_id": MATCH}, "body.question"),
        ({"team_id": TEAM, "question": QUESTION}, "body.match_id"),
        ({"match_id": MATCH, "question": QUESTION}, "body.team_id"),
        ({**BODY, "question": ""}, "body.question"),
        ({**BODY, "question": "   "}, "body.question"),
        ({**BODY, "question": "\x1f"}, "body.question"),  # white space for Python only
        ({**BODY, "question": " \x1c\n\x1e "}, "body.question"),
        ({**BODY, "question": "\u200b"}, "body.question"),  # nothing that can be seen
        ({**BODY, "question": "\ufeff \u2060\u00ad\x00"}, "body.question"),
        ({**BODY, "question": 7}, "body.question"),
        ({**BODY, "question": ["zq-secret-value"]}, "body.question"),
        ({**BODY, "match_id": ""}, "body.match_id"),
        ({**BODY, "match_id": "m" * 101}, "body.match_id"),
        ({**BODY, "team_id": ""}, "body.team_id"),
        ({**BODY, "team_id": "t" * 101}, "body.team_id"),
        ({**BODY, "team_id": None}, "body.team_id"),
        ({**BODY, "model": "zq-secret-value"}, "body.model"),  # the caller cannot choose a model
        ({**BODY, "purpose": "evaluation"}, "body.purpose"),
        ({**BODY, "user_id": "u-99"}, "body.user_id"),  # the user comes from the token
        ([BODY], "body"),
        ("zq-secret-value", "body"),
        (None, "body"),
    ],
)
async def test_as10_a_body_that_does_not_fit_the_schema_is_refused(body: Any, where: str) -> None:
    rig = answering()

    response = await post(
        rig, content=json.dumps(body), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert error_of(response) == "invalid_request"
    message = response.json()["error"]["message"]
    assert message.startswith(where)
    assert "zq-secret-value" not in message  # where and what kind, never the value
    assert nothing_was_called(rig)
    assert rig.provider.calls == []


async def test_as10_ids_of_exactly_the_longest_length_fit_the_schema() -> None:
    # 403 and not 422: the body was read, and then neither the match nor the team is the coach's.
    rig = answering(provider=SpyProvider(access=False))

    match = await post(rig, {**BODY, "match_id": "m" * 100})
    team = await post(rig, {**BODY, "team_id": "t" * 100})

    assert (match.status_code, team.status_code) == (403, 403)
    assert rig.provider.calls == [("check_access", ("m" * 100, TEAM), COACH)]


@pytest.mark.parametrize(
    "content", [b"", b"{", b'{"team_id": "t-01",', b"\xff\xfe{}", b"NaN", b"[" * 12_000]
)
async def test_as10_a_body_that_is_not_json_is_refused(content: bytes) -> None:
    rig = answering()

    response = await post(rig, content=content, headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    assert error_of(response) == "invalid_request"
    assert nothing_was_called(rig)


@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None]
)
async def test_as10_only_json_is_accepted(content_type: str | None) -> None:
    rig = answering()
    headers = {"Content-Type": content_type} if content_type else {}

    response = await post(rig, content=json.dumps(BODY).encode(), headers=headers)

    assert response.status_code == 415
    assert error_of(response) == "unsupported_media_type"
    assert nothing_was_called(rig)


@pytest.mark.parametrize(
    "content_type", ["application/json; charset=utf-8", "application/vnd.tacticlens+json"]
)
async def test_as10_other_ways_to_name_json_are_accepted(content_type: str) -> None:
    rig = answering()

    response = await post(
        rig,
        content=json.dumps(BODY).encode(),
        headers={"Content-Type": content_type},
    )

    assert response.status_code == 200


async def test_as10_a_question_in_turkish_arrives_unchanged() -> None:
    rig = answering()
    question = "Bu maçta ne kadar yoğun pres yaptık, şut sayımız kaçtı?"

    response = await post(rig, {**BODY, "question": question})

    assert response.status_code == 200
    assert rig.calls()[0].messages[1]["content"] == question


async def test_as10_the_route_is_described_in_the_api_document() -> None:
    schema = make_app(answering()).openapi()

    route = schema["paths"]["/assistant/ask"]["post"]
    assert route["requestBody"]["required"] is True
    body = route["requestBody"]["content"]["application/json"]["schema"]
    assert body["title"] == "AskRequest"
    assert set(body["properties"]) == {"team_id", "match_id", "question"}
    assert set(body["required"]) == {"team_id", "match_id", "question"}
    answer = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert answer == {"$ref": "#/components/schemas/AssistantAnswer"}
    for status in ("401", "402", "403", "413", "415", "422", "502", "503"):
        error = route["responses"][status]["content"]["application/json"]["schema"]
        assert error == {"$ref": "#/components/schemas/ErrorBody"}, status
    assert route["security"] == [{"HTTPBearer": []}]


async def test_as10_other_methods_are_not_allowed() -> None:
    rig = answering()
    transport = httpx.ASGITransport(app=make_app(rig))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            "/assistant/ask", headers={"Authorization": f"Bearer {COACH_TOKEN}"}
        )

    assert response.status_code == 405
    assert error_of(response) == "not_allowed"


# --- AS-11 and AS-13: who may ask about which match ---------------------------------


async def test_as11_a_match_outside_the_library_of_the_team_is_forbidden() -> None:
    rig = answering(provider=SpyProvider(access=False))

    response = await post(rig, {**BODY, "match_id": "m-900"})

    assert response.status_code == 403
    assert error_of(response) == "forbidden"
    assert "m-900" not in response.text
    assert nothing_was_called(rig)
    assert await rows(rig) == []


async def test_as11_a_match_that_does_not_exist_gets_the_same_reply() -> None:
    replies = set()
    for match_id in ("m-900", "m-does-not-exist"):
        response = await post(
            answering(provider=SpyProvider(access=False)), {**BODY, "match_id": match_id}
        )
        replies.add((response.status_code, response.text))

    assert len(replies) == 1


async def test_as11_a_question_above_the_length_limit_is_refused() -> None:
    rig = answering(config=assistant_config(max_question_chars=50))

    response = await post(rig, {**BODY, "question": "x" * 51})

    assert response.status_code == 413
    assert error_of(response) == "input_too_large"
    assert nothing_was_called(rig)
    assert rig.provider.calls == []


@pytest.mark.parametrize("token", ["unit-test-token-player", "unit-test-token-outsider"])
async def test_as13_a_player_or_a_member_of_another_team_is_forbidden(token: str) -> None:
    rig = answering()

    response = await post(rig, token=token)

    assert response.status_code == 403
    assert error_of(response) == "forbidden"
    assert nothing_was_called(rig)
    assert rig.provider.calls == []
    assert await rows(rig) == []


async def test_as13_the_team_of_the_body_is_checked_against_the_token() -> None:
    # A coach of t-01 names another team in the body: its quota is not his to spend.
    rig = answering()

    response = await post(rig, {**BODY, "team_id": "t-02"})

    assert response.status_code == 403
    assert nothing_was_called(rig)


# --- AS-14: no valid token; a body that is too large ---------------------------------

BROKEN_BODIES = [b"", b"{", b"\xff\xfe", json.dumps({"question": 7}).encode(), b"x" * 100_000]


@pytest.mark.parametrize("content", BROKEN_BODIES)
@pytest.mark.parametrize("token", [None, "not-a-token-of-this-service", ""])
async def test_as14_without_a_valid_token_the_reply_is_401_whatever_the_body(
    content: bytes, token: str | None
) -> None:
    rig = answering()

    response = await post(
        rig, content=content, token=token, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 401
    assert error_of(response) == "invalid_credentials"
    assert response.headers["www-authenticate"] == "Bearer"
    assert nothing_was_called(rig)
    assert rig.provider.calls == []


async def test_as14_without_a_valid_token_the_body_is_not_read() -> None:
    rig = answering()
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(50):
            sent += 1
            yield b"x" * 1000

    response = await post(rig, content=body(), token=None)

    assert response.status_code == 401
    assert sent <= 1


async def test_as14_a_body_that_declares_too_many_bytes_is_refused_unread() -> None:
    rig = answering(config=assistant_config(max_body_bytes=4096))
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        sent += 1
        yield b" " * 4097

    response = await post(
        rig,
        content=body(),
        headers={"Content-Type": "application/json", "Content-Length": "4097"},
    )

    assert response.status_code == 413
    assert error_of(response) == "request_too_large"
    assert "4096" in response.json()["error"]["message"]
    assert sent == 0
    assert nothing_was_called(rig)
    assert rig.provider.calls == []


async def test_as14_a_client_that_goes_away_while_sending_is_no_error_of_the_service(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = answering()
    messages = [
        {"type": "http.request", "body": b'{"team_id": ', "more_body": True},
        {"type": "http.disconnect"},
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/assistant/ask",
        "raw_path": b"/assistant/ask",
        "query_string": b"",
        "root_path": "",
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
        "headers": [
            (b"authorization", f"Bearer {COACH_TOKEN}".encode()),
            (b"content-type", b"application/json"),
        ],
    }

    async def receive() -> dict[str, Any]:
        return messages.pop(0) if len(messages) > 1 else messages[0]

    async def send(message: dict[str, Any]) -> None:
        pass  # nobody is there to receive it

    await make_app(rig)(scope, receive, send)

    assert [record for record in caplog.records if record.levelname == "ERROR"] == []
    assert nothing_was_called(rig)


async def test_as14_a_body_without_a_declared_length_is_cut_off_at_the_limit() -> None:
    rig = answering(config=assistant_config(max_body_bytes=4096))
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(100):
            sent += 1
            yield b" " * 1000  # white space: valid JSON would follow, if anybody read on

    response = await post(rig, content=body(), headers={"Content-Type": "application/json"})

    assert response.status_code == 413
    assert error_of(response) == "request_too_large"
    assert sent <= 6  # reading stopped just above the limit, not after 100 000 bytes
    assert nothing_was_called(rig)


async def test_as14_a_body_of_exactly_the_limit_is_read() -> None:
    content = json.dumps(BODY).encode()
    rig = answering(config=assistant_config(max_body_bytes=len(content)))

    response = await post(rig, content=content, headers={"Content-Type": "application/json"})

    assert response.status_code == 200


async def test_as14_a_declared_length_that_is_not_a_number_is_refused() -> None:
    rig = answering()

    response = await post(
        rig,
        content=json.dumps(BODY).encode(),
        headers={"Content-Type": "application/json", "Content-Length": "many"},
    )

    assert response.status_code == 400
    assert error_of(response) == "bad_request"
    assert nothing_was_called(rig)


# --- AS-18, and the HTTP side of AS-04, AS-16 and AS-17 -------------------------------


async def test_as18_a_team_without_quota_left_is_refused_before_any_model_or_tool() -> None:
    rig = answering()
    await rig.h.store.set_quota(TEAM, ONE_REQUEST - 1, updated_by="test")

    response = await post(rig)

    assert response.status_code == 402
    assert error_of(response) == "quota_exceeded"
    assert nothing_was_called(rig)


async def test_as04_an_answer_that_stays_unsupported_is_an_error_without_its_text() -> None:
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_METRICS),
                says("zq-invented: the PPDA was 7.5."),
                says("zq-invented: the PPDA was 8."),
            ]
        }
    )

    response = await post(rig)

    assert response.status_code == 502
    assert error_of(response) == "ungrounded_answer"
    assert "zq-invented" not in response.text
    assert "7.5" not in response.text


async def test_as16_an_answer_of_the_local_model_is_marked() -> None:
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: list(ANSWERS)})

    response = await post(rig)

    assert response.status_code == 200
    assert response.json()["fallback_used"] is True
    assert response.json()["model"] == "llama3.1:8b"


async def test_as16_when_no_model_answers_the_reply_is_503() -> None:
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: Fail("connection")})

    response = await post(rig)

    assert response.status_code == 503
    assert error_of(response) == "all_models_failed"


async def test_as17_a_failing_metrics_provider_is_503_and_says_nothing_about_the_cause() -> None:
    provider = SpyProvider(team_metrics_result=RuntimeError("zq-database-password"))
    rig = make_assistant({PRIMARY: list(ANSWERS)}, provider=provider)

    response = await post(rig)

    assert response.status_code == 503
    assert error_of(response) == "metrics_unavailable"
    assert "zq-database-password" not in response.text
    assert "RuntimeError" not in response.text
    assert "team_metrics" not in response.text
