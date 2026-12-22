"""Development stand-in for the backend's authentication: a fixed table of tokens.

The table comes from the ``DEV_AUTH_TOKENS`` setting in ``.env`` and never from
code. Without that setting no token is accepted.
"""

import hmac
import json

from pydantic import ValidationError

from tacticlens_ai.auth.base import AuthContext, InvalidCredentials, Membership


class StaticTokenAuthProvider:
    def __init__(self, tokens: dict[str, AuthContext]) -> None:
        if any(not token.strip() for token in tokens):
            raise ValueError("an empty token cannot be configured")
        self._tokens = {token.encode(): context for token, context in tokens.items()}

    @classmethod
    def from_json(cls, text: str) -> "StaticTokenAuthProvider":
        """Read the ``DEV_AUTH_TOKENS`` setting.

        The format is one JSON object:
        ``{"<token>": {"user_id": "...", "teams": {"<team id>": "<role>"}, "is_admin": false}}``.
        """
        problem: str | None = None
        try:
            tokens = {
                token: AuthContext(
                    user_id=entry["user_id"],
                    memberships=[
                        Membership(team_id=team_id, role=role)
                        for team_id, role in entry.get("teams", {}).items()
                    ],
                    is_admin=entry.get("is_admin", False),
                )
                for token, entry in json.loads(text).items()
            }
        except (ValueError, TypeError, KeyError, AttributeError, ValidationError) as error:
            problem = type(error).__name__
        if problem is not None:
            # The setting holds secrets: say what kind of problem it is, not what the text was.
            # Raised outside the handler, because the parser's error holds the whole text.
            raise ValueError(
                "DEV_AUTH_TOKENS is not valid: expected a JSON object that maps each token to "
                '{"user_id": "...", "teams": {"<team id>": "<role>"}, "is_admin": false} '
                f"({problem})"
            )
        return cls(tokens)

    async def authenticate(self, token: str) -> AuthContext:
        candidate = token.encode()
        found: AuthContext | None = None
        # Every configured token is compared, in constant time, so that the time a refusal
        # takes says nothing about how close a guess was.
        for known, context in self._tokens.items():
            if hmac.compare_digest(known, candidate):
                found = context
        if found is None:
            raise InvalidCredentials
        return found
