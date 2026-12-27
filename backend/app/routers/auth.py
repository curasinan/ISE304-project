"""Registration, login and password reset (WBS-1.2; FR-01, FR-02, FR-03; UC-01, UC-02)."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.deps import Config, CurrentUser, Db
from app.errors import ApiError
from app.invitations import accept, open_invitation
from app.mail import send_link
from app.models import PasswordResetToken, User, now
from app.schemas import (
    ForgotPasswordRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserOut,
)
from app.security import (
    check_password_rule,
    clean_email,
    create_access_token,
    hash_link_token,
    hash_password,
    new_link_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", status_code=201, response_class=Response)
def register(body: RegisterRequest, db: Db) -> None:
    email = clean_email(body.email)
    check_password_rule(body.password)
    in_use = ApiError(
        409, "email_in_use", "An account with this e-mail address already exists.", "email"
    )
    if db.scalar(select(User.user_id).filter_by(email=email)):
        raise in_use
    user = User(name=body.name, email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # registered by another request in the same moment
        raise in_use from None
    if body.invitation_token:
        accept(db, open_invitation(db, body.invitation_token), user)
    db.commit()


@router.post("/token")
def log_in(
    form: Annotated[OAuth2PasswordRequestForm, Depends()], db: Db, settings: Config
) -> TokenResponse:
    user = db.scalar(select(User).filter_by(email=form.username.strip().lower()))
    if not verify_password(form.password, user.password_hash if user else None):
        # Does not say which of the two is wrong (UC-01 E2).
        raise ApiError(
            401,
            "invalid_credentials",
            "The e-mail address or the password is not correct. Please try again.",
        )
    if not user.is_active:
        raise ApiError(
            403,
            "account_deactivated",
            "This account is deactivated. Ask the administrator of the platform.",
        )
    return TokenResponse(access_token=create_access_token(user, settings))


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut.of(user)


@router.post("/forgot-password", status_code=202, response_class=Response)
def forgot_password(
    body: ForgotPasswordRequest, db: Db, settings: Config, tasks: BackgroundTasks
) -> None:
    """The same answer for every address, so that nobody learns who has an account (UC-02 A1)."""
    user = db.scalar(select(User).filter_by(email=body.email.strip().lower(), is_active=True))
    if user is None:
        return
    token, token_hash = new_link_token()
    expires_at = now() + timedelta(minutes=settings.reset_link_minutes)
    db.add(PasswordResetToken(user_id=user.user_id, token_hash=token_hash, expires_at=expires_at))
    db.commit()
    tasks.add_task(
        send_link,
        settings,
        user.email,
        "Reset your TacticLens password",
        f"Set a new password within {settings.reset_link_minutes} minutes:",
        f"{settings.web_url}/reset-password/{token}",
    )


@router.post("/reset-password", status_code=204)
def reset_password(body: ResetPasswordRequest, db: Db) -> None:
    check_password_rule(body.password)
    # One statement checks the link and uses it up, so it cannot work twice at the same time.
    user_id = db.scalar(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == hash_link_token(body.token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now(),
        )
        .values(used_at=now())
        .returning(PasswordResetToken.user_id)
    )
    if user_id is None:
        raise ApiError(
            410, "invalid_reset_link", "This reset link has expired or was already used."
        )
    # Other open links of the user end too, and so do all sessions (UC-02 step 5).
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now())
    )
    user = db.get_one(User, user_id)
    user.password_hash = hash_password(body.password)
    user.token_version += 1
    db.commit()
