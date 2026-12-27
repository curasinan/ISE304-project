"""Authentication interface and its development stand-in."""

from tacticlens_ai.auth.base import AuthContext, AuthProvider, InvalidCredentials, Membership
from tacticlens_ai.auth.static import StaticTokenAuthProvider
from tacticlens_ai.settings import Settings

__all__ = [
    "AuthContext",
    "AuthProvider",
    "InvalidCredentials",
    "Membership",
    "StaticTokenAuthProvider",
    "build_auth_provider",
]


def build_auth_provider(settings: Settings) -> AuthProvider:
    """The development stand-in, built from the settings.

    Without ``DEV_AUTH_TOKENS`` the table is empty and no token is accepted.
    """
    if settings.dev_auth_tokens is None:
        return StaticTokenAuthProvider({})
    return StaticTokenAuthProvider.from_json(settings.dev_auth_tokens.get_secret_value())
