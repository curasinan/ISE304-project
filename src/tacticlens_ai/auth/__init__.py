"""Authentication interface, the login of the backend and a development stand-in."""

from tacticlens_ai.auth.backend import BackendAuthProvider
from tacticlens_ai.auth.base import (
    AuthContext,
    AuthProvider,
    AuthUnavailable,
    InvalidCredentials,
    Membership,
)
from tacticlens_ai.auth.static import StaticTokenAuthProvider
from tacticlens_ai.settings import Settings

__all__ = [
    "AuthContext",
    "AuthProvider",
    "AuthUnavailable",
    "BackendAuthProvider",
    "InvalidCredentials",
    "Membership",
    "StaticTokenAuthProvider",
    "build_auth_provider",
]


def build_auth_provider(settings: Settings) -> AuthProvider:
    """The login of the backend, or the development stand-in when no backend is set.

    With a backend, ``DEV_AUTH_TOKENS`` does nothing. Without both no token is accepted.
    """
    if settings.backend_url is not None:
        return BackendAuthProvider(settings.backend_url)
    if settings.dev_auth_tokens is None:
        return StaticTokenAuthProvider({})
    return StaticTokenAuthProvider.from_json(settings.dev_auth_tokens.get_secret_value())
