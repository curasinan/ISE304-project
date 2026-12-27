"""Users, teams, storage, AI cost and quotas for the administrator (WBS-10.1; FR-40 to FR-42)."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.deps import Administrator, Config, Db, administrator
from app.errors import ApiError
from app.members import change_role
from app.models import AiUsage, Event, Match, Membership, Report, Team, User
from app.schemas import (
    AdminMembershipOut,
    AdminUserOut,
    ChangeUserRequest,
    CoachOut,
    PlatformUsageOut,
    QuotaRequest,
    RoleRequest,
    TeamUsageOut,
)

# The dependency of the router refuses everybody else, also for a route that is added later.
router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(administrator)])

MICRO = 1_000_000
MAX_QUOTA_USD = 1_000_000
# The storage is an estimate: rows times their usual size with indexes, measured in PostgreSQL.
EVENT_BYTES, REPORT_BYTES = 250, 2_500

Month = Annotated[str, Query(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]


@router.get("/users")
def list_users(db: Db) -> list[AdminUserOut]:
    users = db.scalars(
        select(User)
        .options(selectinload(User.memberships).joinedload(Membership.team))
        .order_by(func.lower(User.name), User.user_id)
    )
    return [
        AdminUserOut(
            user_id=u.user_id,
            name=u.name,
            email=u.email,
            is_admin=u.is_admin,
            is_active=u.is_active,
            memberships=[
                AdminMembershipOut(
                    membership_id=m.membership_id,
                    team_id=m.team_id,
                    team_name=m.team.name,
                    role=m.role,
                )
                for m in u.memberships
            ],
        )
        for u in users
    ]


@router.patch("/users/{user_id}", status_code=204)
def change_user(user_id: str, body: ChangeUserRequest, admin: Administrator, db: Db) -> None:
    # The lock makes two administrators who remove each other at the same time wait in line.
    active_admins = set(
        db.scalars(
            select(User.user_id)
            .filter_by(is_admin=True, is_active=True)
            .order_by(User.user_id)
            .with_for_update()
        )
    )
    user = db.get(User, user_id, populate_existing=True)
    if user is None:
        raise ApiError(404, "user_not_found", "This user does not exist.")
    is_admin = user.is_admin if body.is_admin is None else body.is_admin
    is_active = user.is_active if body.is_active is None else body.is_active
    if not is_active and user_id == admin.user_id:
        raise ApiError(409, "own_account", "You cannot deactivate your own account.")
    if active_admins == {user_id} and not (is_admin and is_active):
        raise ApiError(
            409,
            "last_administrator",
            "This is the last administrator, so the role cannot be removed.",
        )
    if user.is_active and not is_active:
        user.token_version += 1  # old sessions stay ended when the account is activated again
    user.is_admin, user.is_active = is_admin, is_active
    db.commit()


@router.patch("/memberships/{membership_id}", status_code=204)
def change_membership(membership_id: str, body: RoleRequest, db: Db) -> None:
    membership = db.get(Membership, membership_id)
    if membership is None:
        raise ApiError(404, "membership_not_found", "This user is no longer in the team.")
    change_role(db, membership, body.role)
    db.commit()


@router.put("/teams/{team_id}/quota", status_code=204)
def set_quota(team_id: str, body: QuotaRequest, db: Db) -> None:
    amount = body.monthly_quota_usd
    if not 0 <= amount <= MAX_QUOTA_USD:
        raise ApiError(422, "invalid_quota", "Enter an amount of 0 or more.", "monthly_quota_usd")
    team = db.get(Team, team_id)
    if team is None:
        raise ApiError(404, "team_not_found", "This team does not exist.")
    team.monthly_ai_quota_micro_usd = round(amount * MICRO)
    db.commit()


def _per_team(db: Session, query) -> dict[str, tuple]:
    return {team_id: tuple(values) for team_id, *values in db.execute(query)}


@router.get("/usage")
def platform_usage(month: Month, db: Db, settings: Config) -> PlatformUsageOut:
    """Members, matches and storage are those of now; requests, tokens and cost of the month."""
    year, number = map(int, month.split("-"))
    start = datetime(year, number, 1, tzinfo=UTC)
    end = datetime(year + number // 12, number % 12 + 1, 1, tzinfo=UTC)

    used = _per_team(
        db,
        select(
            AiUsage.team_id,
            # The attempts of one request (retries, fallback) count once.
            func.count(AiUsage.request_id.distinct()),
            func.coalesce(func.sum(AiUsage.input_tokens), 0)
            + func.coalesce(func.sum(AiUsage.output_tokens), 0),
            func.sum(AiUsage.cost_micro_usd),
        )
        .where(AiUsage.created_at >= start, AiUsage.created_at < end)
        .group_by(AiUsage.team_id),
    )
    count = func.count()
    matches = _per_team(db, select(Match.team_id, count).group_by(Match.team_id))
    reports = _per_team(db, select(Report.team_id, count).group_by(Report.team_id))
    events = _per_team(
        db,
        select(Match.team_id, count)
        .join(Event, Event.match_id == Match.match_id)
        .group_by(Match.team_id),
    )
    members: dict[str, list[tuple[str, User]]] = {}
    for m in db.scalars(
        select(Membership).options(selectinload(Membership.user)).order_by(Membership.created_at)
    ):
        members.setdefault(m.team_id, []).append((m.role, m.user))

    teams = []
    for team in db.scalars(select(Team).order_by(func.lower(Team.name), Team.team_id)):
        own = members.get(team.team_id, [])
        requests, tokens, cost = used.get(team.team_id, (0, 0, 0))
        quota = team.monthly_ai_quota_micro_usd
        teams.append(
            TeamUsageOut(
                team_id=team.team_id,
                name=team.name,
                coaches=[CoachOut(name=u.name, email=u.email) for r, u in own if r == "coach"],
                members=len(own),
                matches=matches.get(team.team_id, (0,))[0],
                storage_bytes=events.get(team.team_id, (0,))[0] * EVENT_BYTES
                + reports.get(team.team_id, (0,))[0] * REPORT_BYTES,
                requests=requests,
                tokens=tokens,
                cost_usd=int(cost) / MICRO,
                monthly_quota_usd=settings.ai_default_quota_usd if quota is None else quota / MICRO,
            )
        )
    return PlatformUsageOut(
        active_users=db.scalar(select(count).select_from(User).filter_by(is_active=True)),
        monthly_budget_usd=settings.ai_monthly_budget_usd,
        teams=teams,
    )
