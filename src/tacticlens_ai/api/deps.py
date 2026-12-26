"""Dependencies shared by the HTTP routes."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from tacticlens_ai.auth import AuthContext, AuthProvider, InvalidCredentials

# auto_error=False: a missing or malformed header is answered by this project's own
# error envelope, not by FastAPI's default body.
_bearer = HTTPBearer(auto_error=False)


async def require_auth(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthContext:
    """The caller's identity, or HTTP 401. Runs before the route, so before any model call."""
    if credentials is None or not credentials.credentials:
        raise InvalidCredentials
    provider: AuthProvider = request.app.state.auth_provider
    return await provider.authenticate(credentials.credentials)
