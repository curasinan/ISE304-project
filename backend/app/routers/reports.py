"""Reports, their PDF and sharing them (WBS-7.1, 7.2; FR-28 to FR-31; UC-12)."""

from collections import Counter

from fastapi import APIRouter, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import CurrentUser, Db, team_membership
from app.errors import ApiError, forbidden
from app.match_metrics import line_up, match_metrics
from app.metrics import SHOOT_OUT
from app.models import Event, Match, Membership, Report, ReportMatch, User
from app.report_pdf import make_pdf
from app.report_text import MatchData, post_match, scouting, side_in
from app.routers.matches import STAFF
from app.schemas import OpponentOut, ReportOut, ReportRequest, ReportSummary, ShareRequest

router = APIRouter(prefix="/api", tags=["reports"])


@router.get("/teams/{team_id}/opponents")
def list_opponents(team_id: str, user: CurrentUser, db: Db) -> list[OpponentOut]:
    """The other teams in the library, with the number of their matches."""
    team = team_membership(db, user, team_id, *STAFF).team
    counts = Counter()
    for match in db.scalars(select(Match).filter_by(team_id=team_id)):
        counts.update({match.home_team, match.away_team})
    return [
        OpponentOut(name=name, matches=n)
        for name, n in sorted(counts.items(), key=lambda item: item[0].casefold())
        if name.casefold() != team.name.casefold()
    ]


def _match_data(db: Session, match: Match) -> tuple[MatchData, dict[str, str]]:
    players = line_up(db, match.match_id)
    shots = db.scalars(
        select(Event)
        .where(Event.match_id == match.match_id, Event.type == "shot", Event.period != SHOOT_OUT)
        .order_by(Event.period, Event.minute)
    ).all()
    names = {a.player_id: a.player.name for a in players}
    data = MatchData(match, match_metrics(db, match), shots, names)
    return data, {a.player_id: a.side for a in players}


@router.post("/reports", status_code=201)
def create_report(body: ReportRequest, user: CurrentUser, db: Db) -> ReportOut:
    team_membership(db, user, body.team_id, *STAFF)
    # Only the library of this team is searched (FR-29, NFR-02).
    library = select(Match).filter_by(team_id=body.team_id).order_by(Match.match_date)
    if body.type == "post_match":
        match = db.scalar(library.filter_by(match_id=body.match_id))
        if match is None:
            raise ApiError(404, "match_not_found", "This match does not exist.", "match_id")
        matches, opponent = [match], None
        sections = post_match(*_match_data(db, match))
    else:
        matches = [m for m in db.scalars(library) if side_in(m, body.opponent_name)]
        if not matches:
            raise ApiError(
                409,
                "no_matches_of_opponent",
                "Your library has no match of this opponent. Import one first.",
                "opponent_name",
            )
        # Written as in the match data, whatever the spelling of the request.
        last = matches[-1]
        opponent = last.home_team if side_in(last, body.opponent_name) == "home" else last.away_team
        sections = scouting(opponent, [_match_data(db, m)[0] for m in matches])
    report = Report(
        team_id=body.team_id,
        created_by=user.user_id,
        type=body.type,
        opponent_name=opponent,
        sections={"title": _title(opponent, matches[0]), **sections},
    )
    db.add(report)
    db.flush()
    db.add_all(ReportMatch(report_id=report.report_id, match_id=m.match_id) for m in matches)
    db.commit()
    return _full(db, report)


def _title(opponent: str | None, match: Match) -> str:
    if opponent:
        return opponent
    return f"{match.home_team} {match.home_score}-{match.away_score} {match.away_team}"


def _summary(db: Session, report: Report) -> ReportSummary:
    author = db.get(User, report.created_by) if report.created_by else None
    return ReportSummary(
        report_id=report.report_id,
        team_id=report.team_id,
        type=report.type,
        title=report.sections["title"],
        author=author.name if author else None,
        created_at=report.created_at,
        shared_with_players=report.shared_with_players,
    )


def _full(db: Session, report: Report) -> ReportOut:
    used = select(ReportMatch.match_id).filter_by(report_id=report.report_id)
    return ReportOut(
        **_summary(db, report).model_dump(),
        match_ids=sorted(db.scalars(used)),
        sections=report.sections,
    )


def _visible_report(db: Session, user: User, report_id: str, *roles: str) -> Report:
    """A report that a player may not see gets the same answer as one that does not exist."""
    found = db.execute(
        select(Report, Membership.role)
        .join(Membership, Membership.team_id == Report.team_id)
        .where(Report.report_id == report_id, Membership.user_id == user.user_id)
    ).first()
    if found is None or (found.role == "player" and not found[0].shared_with_players):
        raise ApiError(404, "report_not_found", "This report does not exist.")
    if roles and found.role not in roles:
        raise forbidden()
    return found[0]


@router.get("/reports")
def list_reports(team_id: str, user: CurrentUser, db: Db) -> list[ReportSummary]:
    """The newest first; players see the shared ones only."""
    role = team_membership(db, user, team_id).role
    reports = select(Report).filter_by(team_id=team_id).order_by(Report.created_at.desc())
    if role == "player":
        reports = reports.filter_by(shared_with_players=True)
    return [_summary(db, r) for r in db.scalars(reports)]


@router.get("/reports/{report_id}")
def get_report(report_id: str, user: CurrentUser, db: Db) -> ReportOut:
    return _full(db, _visible_report(db, user, report_id))


@router.get("/reports/{report_id}/pdf", response_class=Response)
def download_report(report_id: str, user: CurrentUser, db: Db) -> Response:
    report = _full(db, _visible_report(db, user, report_id))
    name = f"tacticlens-{report.type.replace('_', '-')}-{report.created_at:%Y-%m-%d}.pdf"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(make_pdf(report), media_type="application/pdf", headers=headers)


@router.patch("/reports/{report_id}")
def share_report(report_id: str, body: ShareRequest, user: CurrentUser, db: Db) -> ReportSummary:
    report = _visible_report(db, user, report_id, "coach")
    report.shared_with_players = body.shared_with_players
    db.commit()
    return _summary(db, report)


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: str, user: CurrentUser, db: Db) -> None:
    db.delete(_visible_report(db, user, report_id, "coach"))
    db.commit()
