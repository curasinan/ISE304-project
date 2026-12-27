"""Who is calling: the interface the AI layer needs from the backend's authentication.

The AI layer never checks passwords and never issues tokens. It turns a bearer
token into an identity through ``AuthProvider`` (docs/contracts.md, section 1).
"""

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class InvalidCredentials(Exception):
    """The token is missing, malformed, expired or unknown."""


class AuthUnavailable(Exception):
    """Nobody could say whether the token is valid. The caller may try again."""


class Season(BaseModel):
    model_config = ConfigDict(frozen=True)

    season_id: str = Field(min_length=1)


class Membership(BaseModel):
    model_config = ConfigDict(frozen=True)

    team_id: str = Field(min_length=1)
    role: str = Field(min_length=1)  # role names are defined by the backend
    # The metrics of the backend are found with these two (tools/backend.py). None: not said,
    # as for a development token. That is something else than a team without a season.
    team_name: str | None = None
    seasons: tuple[Season, ...] | None = None


class AuthContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str = Field(min_length=1)
    # A tuple: one identity object may be handed to many requests, so nobody can change it.
    memberships: tuple[Membership, ...] = ()
    is_admin: bool = False
    # What the user has sent, for the requests to the backend on behalf of this user. It is in
    # no dump and in no text of this object, so that no log and no trace can show it.
    token: SecretStr | None = Field(default=None, exclude=True, repr=False)


class AuthProvider(Protocol):
    async def authenticate(self, token: str) -> AuthContext:
        """Raise ``InvalidCredentials`` for a missing, malformed, expired or unknown token.

        ``AuthUnavailable`` when it cannot be checked at the moment.
        """
