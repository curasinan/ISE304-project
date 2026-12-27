"""Who sends the request, and what this person may do (FR-04, NFR-02).

Roles and the state of the account are read from the database for every request, so a change of
a role or a deactivation applies from the next request on (UC-15).
"""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError, forbidden, unauthorized
from app.models import Match, Membership, User
from app.security import read_access_token
from app.settings import Settings

_bearer = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)


def app_settings(request: Request) -> Settings:
    return request.app.state.settings


Db = Annotated[Session, Depends(get_db)]
Config = Annotated[Settings, Depends(app_settings)]


def current_user(db: Db, settings: Config, token: Annotated[str | None, Depends(_bearer)]) -> User:
    claims = read_access_token(token, settings) if token else None
    user = db.get(User, claims[0]) if claims else None
    if user is None or not user.is_active or user.token_version != claims[1]:
        raise unauthorized()
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def administrator(user: CurrentUser) -> User:
    if not user.is_admin:
        raise forbidden("Only an administrator can open the admin panel.")
    return user


Administrator = Annotated[User, Depends(administrator)]


def team_membership(db: Session, user: User, team_id: str, *roles: str) -> Membership:
    """The membership of the user in the team; without roles every member is accepted."""
    membership = db.scalar(select(Membership).filter_by(user_id=user.user_id, team_id=team_id))
    if membership is None:
        raise ApiError(404, "team_not_found", "This team does not exist.")
    if roles and membership.role not in roles:
        raise forbidden()
    return membership


def visible_match(db: Session, user: User, match_id: str, *roles: str) -> Match:
    """A match of another team gets the same answer as one that does not exist."""
    found = db.execute(
        select(Match, Membership.role)
        .join(Membership, Membership.team_id == Match.team_id)
        .where(Match.match_id == match_id, Membership.user_id == user.user_id)
    ).first()
    if found is None:
        raise ApiError(404, "match_not_found", "This match does not exist.")
    if roles and found.role not in roles:
        raise forbidden("Your role does not include this view.")
    return found[0]
