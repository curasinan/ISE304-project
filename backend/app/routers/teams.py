"""Teams, members and invitations (WBS-1.3; FR-04, FR-05; UC-03)."""

from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import Config, CurrentUser, Db, team_membership
from app.errors import ApiError
from app.invitations import accept, open_invitation
from app.mail import send_link
from app.members import change_role, keep_a_coach
from app.models import Invitation, Membership, Player, Season, Team, User, now
from app.schemas import (
    ChangeMemberRequest,
    CreateTeamRequest,
    InvitationOut,
    InviteRequest,
    MemberOut,
    MembershipOut,
    SeasonOut,
    SeasonRequest,
    SeasonSummaryOut,
    TeamInvitationOut,
    TeamMembersOut,
)
from app.season_summary import season_summary
from app.security import clean_email, new_link_token

router = APIRouter(prefix="/api", tags=["teams"])


@router.post("/teams", status_code=201)
def create_team(body: CreateTeamRequest, user: CurrentUser, db: Db) -> MembershipOut:
    team = Team(name=body.name, created_by=user.user_id, seasons=[Season(label=body.season_label)])
    membership = Membership(user_id=user.user_id, team=team, role="coach")
    db.add(membership)
    db.commit()
    return MembershipOut.of(membership)


@router.post("/teams/{team_id}/seasons", status_code=201)
def add_season(team_id: str, body: SeasonRequest, user: CurrentUser, db: Db) -> SeasonOut:
    team_membership(db, user, team_id, "coach")
    season = Season(team_id=team_id, label=body.label)
    db.add(season)
    try:
        db.commit()
    except IntegrityError:
        raise ApiError(409, "season_exists", "The team has this season already.", "label") from None
    return SeasonOut.model_validate(season)


@router.get("/teams/{team_id}/seasons/{season_id}/players")
def get_season_summary(team_id: str, season_id: str, user: CurrentUser, db: Db) -> SeasonSummaryOut:
    """The player summaries of the season (FR-12): both teams of every match in the library."""
    team_membership(db, user, team_id, "coach", "analyst")
    season = db.scalar(select(Season).filter_by(season_id=season_id, team_id=team_id))
    if season is None:
        raise ApiError(404, "season_not_found", "The team has no such season.")
    return SeasonSummaryOut(
        season_id=season_id, label=season.label, **season_summary(db, season_id)
    )


@router.get("/teams/{team_id}/members")
def list_members(team_id: str, user: CurrentUser, db: Db) -> TeamMembersOut:
    own = team_membership(db, user, team_id)
    rows = db.execute(
        select(Membership, User)
        .join(User)
        .where(Membership.team_id == team_id)
        .order_by(Membership.created_at)
    )
    members = [
        MemberOut(
            membership_id=m.membership_id,
            user_id=u.user_id,
            name=u.name,
            email=u.email,
            role=m.role,
            linked_player_id=m.linked_player_id,
        )
        for m, u in rows
    ]
    if own.role != "coach":
        return TeamMembersOut(members=members, invitations=[])
    pending = db.scalars(
        select(Invitation)
        .filter_by(team_id=team_id, status="pending")
        .order_by(Invitation.created_at)
    )
    return TeamMembersOut(members=members, invitations=[_invitation_out(i) for i in pending])


def _invitation_out(invitation: Invitation) -> TeamInvitationOut:
    out = TeamInvitationOut.model_validate(invitation)
    if invitation.expires_at <= now():
        out.status = "expired"
    return out


@router.post("/teams/{team_id}/invitations", status_code=201)
def invite(
    team_id: str,
    body: InviteRequest,
    user: CurrentUser,
    db: Db,
    settings: Config,
    tasks: BackgroundTasks,
) -> TeamInvitationOut:
    """Inviting an address again replaces its open invitation: the old link stops working."""
    team = team_membership(db, user, team_id, "coach").team
    email = clean_email(body.email)
    if db.scalar(
        select(Membership).join(User).where(Membership.team_id == team_id, User.email == email)
    ):
        raise ApiError(409, "already_member", "This person is already in the team.", "email")
    db.execute(
        update(Invitation)
        .where(
            Invitation.team_id == team_id,
            Invitation.email == email,
            Invitation.status == "pending",
        )
        .values(status="cancelled")
    )
    token, token_hash = new_link_token()
    invitation = Invitation(
        team_id=team_id,
        invited_by=user.user_id,
        email=email,
        role=body.role,
        token_hash=token_hash,
        expires_at=now() + timedelta(days=settings.invitation_days),
    )
    db.add(invitation)
    db.commit()
    tasks.add_task(
        send_link,
        settings,
        email,
        f"Invitation to {' '.join(team.name.split())} on TacticLens",
        f"{user.name} invites you to join {team.name} as {body.role}:",
        f"{settings.web_url}/invitations/{token}",
    )
    return _invitation_out(invitation)


@router.delete("/teams/{team_id}/invitations/{invitation_id}", status_code=204)
def cancel_invitation(team_id: str, invitation_id: str, user: CurrentUser, db: Db) -> None:
    team_membership(db, user, team_id, "coach")
    cancelled = db.execute(
        update(Invitation)
        .where(
            Invitation.invitation_id == invitation_id,
            Invitation.team_id == team_id,
            Invitation.status == "pending",
        )
        .values(status="cancelled")
    )
    if not cancelled.rowcount:
        raise ApiError(404, "invitation_not_found", "This invitation is not open any more.")
    db.commit()


def _member(db: Session, team_id: str, membership_id: str) -> Membership:
    member = db.get(Membership, membership_id)
    if member is None or member.team_id != team_id:
        raise ApiError(404, "member_not_found", "This member does not exist.")
    return member


@router.patch("/teams/{team_id}/members/{membership_id}")
def change_member(
    team_id: str, membership_id: str, body: ChangeMemberRequest, user: CurrentUser, db: Db
) -> MembershipOut:
    team_membership(db, user, team_id, "coach")
    member = _member(db, team_id, membership_id)
    if body.role:
        change_role(db, member, body.role)
    if "linked_player_id" in body.model_fields_set:
        if body.linked_player_id is not None:
            if member.role != "player":
                raise ApiError(
                    422,
                    "not_a_player",
                    "Only a member with the player role can be linked.",
                    "linked_player_id",
                )
            player = db.get(Player, body.linked_player_id)
            if player is None or player.team_id != team_id:
                raise ApiError(
                    404,
                    "player_not_found",
                    "This player is not in the match data of the team.",
                    "linked_player_id",
                )
        member.linked_player_id = body.linked_player_id
    db.commit()
    return MembershipOut.of(member)


@router.delete("/teams/{team_id}/members/{membership_id}", status_code=204)
def remove_member(team_id: str, membership_id: str, user: CurrentUser, db: Db) -> None:
    team_membership(db, user, team_id, "coach")
    member = _member(db, team_id, membership_id)
    keep_a_coach(db, member)
    db.delete(member)
    db.commit()


@router.get("/invitations/{token}")
def look_up_invitation(token: str, db: Db) -> InvitationOut:
    invitation = open_invitation(db, token)
    return InvitationOut(
        email=invitation.email, team_name=invitation.team.name, role=invitation.role
    )


@router.post("/invitations/{token}/accept", status_code=204)
def accept_invitation(token: str, user: CurrentUser, db: Db) -> None:
    accept(db, open_invitation(db, token), user)
    db.commit()
