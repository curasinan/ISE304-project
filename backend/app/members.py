from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Membership, Team


def keep_a_coach(db: Session, member: Membership) -> None:
    """Refuses to take away the last coach. The lock makes two such requests wait in line."""
    if member.role != "coach":
        return
    db.execute(select(Team.team_id).filter_by(team_id=member.team_id).with_for_update())
    coaches = select(func.count()).select_from(Membership)
    if db.scalar(coaches.filter_by(team_id=member.team_id, role="coach")) == 1:
        raise ApiError(409, "last_coach", "A team needs at least one coach.")


def change_role(db: Session, member: Membership, role: str) -> None:
    """Only a player is linked to a player of the match data, so another role ends the link."""
    if role == member.role:
        return
    keep_a_coach(db, member)
    member.role = role
    member.linked_player_id = None
