from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Invitation, Membership, User, now
from app.security import hash_link_token


def open_invitation(db: Session, token: str) -> Invitation:
    invitation = db.scalar(
        select(Invitation)
        .where(
            Invitation.token_hash == hash_link_token(token),
            Invitation.status == "pending",
            Invitation.expires_at > now(),
        )
        .with_for_update()
    )
    if invitation is None:
        raise ApiError(
            410,
            "invitation_expired",
            "This invitation link has expired. Ask the coach to send a new one.",
        )
    return invitation


def accept(db: Session, invitation: Invitation, user: User) -> None:
    if invitation.email != user.email:
        raise ApiError(
            403,
            "wrong_account",
            f"This invitation was sent to {invitation.email}. Sign in with that account.",
        )
    if db.scalar(select(Membership).filter_by(user_id=user.user_id, team_id=invitation.team_id)):
        raise ApiError(409, "already_member", "You are already a member of this team.")
    invitation.status = "accepted"
    db.add(Membership(user_id=user.user_id, team_id=invitation.team_id, role=invitation.role))
