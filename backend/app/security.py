import hashlib
import re
import secrets
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.errors import ApiError
from app.models import User, now
from app.settings import Settings

ALGORITHM = "HS256"
_hasher = PasswordHasher()
# Checked for an unknown address, so that the answer takes as long as for a known one.
_UNKNOWN_USER_HASH = _hasher.hash(secrets.token_urlsafe())


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _UNKNOWN_USER_HASH, password) and bool(password_hash)
    except (VerifyMismatchError, InvalidHashError):
        return False


def check_password_rule(password: str) -> None:
    """The rule of the web client: at least 8 characters, with a letter and a number."""
    long_enough = 8 <= len(password) <= 128
    if not (long_enough and any(c.isalpha() for c in password) and re.search("[0-9]", password)):
        raise ApiError(
            422, "invalid_password", "The password does not meet the rule below.", "password"
        )


def clean_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ApiError(422, "invalid_email", "Enter a valid e-mail address.", "email")
    return email


def create_access_token(user: User, settings: Settings) -> str:
    issued = now()
    claims = {
        "sub": user.user_id,
        "ver": user.token_version,
        "iat": issued,
        "exp": issued + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def read_access_token(token: str, settings: Settings) -> tuple[str, int] | None:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "ver", "exp"]},
        )
    except jwt.InvalidTokenError:
        return None
    return claims["sub"], claims["ver"]


def new_link_token() -> tuple[str, str]:
    """A token for a link in an e-mail, and its hash. Only the hash is stored."""
    token = secrets.token_urlsafe(32)
    return token, hash_link_token(token)


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
