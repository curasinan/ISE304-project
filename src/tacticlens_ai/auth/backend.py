"""The login of the backend: it is asked who a token belongs to (docs/contracts.md, section 1).

The backend reads the account and the roles from its database at every request. Its answer is
not kept here, so a changed role or a deactivated user counts from the next question on
(UC-15), and this service does not need the key that signs the tokens.
"""

import logging

import httpx
from pydantic import SecretStr, ValidationError

from tacticlens_ai.auth.base import AuthContext, AuthUnavailable, InvalidCredentials

logger = logging.getLogger("tacticlens_ai.auth")

_TIMEOUT_SECONDS = 5.0


def backend_client(
    url: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=url,
        timeout=_TIMEOUT_SECONDS,
        # A connection for each request: none is left over that a new start of the
        # backend has closed, or that this service would have to close at its end.
        limits=httpx.Limits(max_keepalive_connections=0),
        trust_env=False,  # a token does not take the way through a proxy
        transport=transport,
    )


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class BackendAuthProvider:
    def __init__(self, url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = backend_client(url, transport=transport)

    async def authenticate(self, token: str) -> AuthContext:
        if not (token and token.isascii() and token.isprintable()):
            raise InvalidCredentials
        try:
            answer = await self._client.get("/api/auth/me", headers=bearer(token))
            if answer.status_code == 401:
                raise InvalidCredentials
            answer.raise_for_status()  # a redirect is an error too
            identity = AuthContext.model_validate_json(answer.content)
            return identity.model_copy(update={"token": SecretStr(token)})
        except (httpx.HTTPError, ValidationError) as error:
            # Its kind only: the text of a validation error repeats the answer.
            logger.error("the backend could not check a token (%s)", type(error).__name__)
            raise AuthUnavailable from None
