"""Tables of the general data model (Requirements Analysis, section 5.1).

The differences from the diagram are listed in backend/README.md.
"""

from datetime import UTC, date, datetime
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    LargeBinary,
    MetaData,
    String,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

TEAM_ROLES = ("coach", "analyst", "player")
Json = JSON().with_variant(JSONB(), "postgresql")


def new_id() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator):
    """A time in UTC. SQLite gives it back without the time zone, so it is put on again."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    listed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({listed})", name=column)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map: ClassVar = {str: String(200), datetime: UtcDateTime}


def key() -> Mapped[str]:
    return mapped_column(String(64), primary_key=True, default=new_id)


def ref(target: str, *, ondelete: str = "CASCADE", **kwargs):
    return mapped_column(String(64), ForeignKey(target, ondelete=ondelete), index=True, **kwargs)


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[str] = key()
    name: Mapped[str]
    email: Mapped[str] = mapped_column(String(254), unique=True)  # always lower case
    password_hash: Mapped[str]
    is_admin: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)
    # Part of every access token: raising it ends all sessions of the user.
    token_version: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=now)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="user", order_by="Membership.created_at", cascade="all, delete-orphan"
    )


class Team(Base):
    __tablename__ = "teams"

    team_id: Mapped[str] = key()
    name: Mapped[str]
    # Null: the default of the AI gateway applies (docs/contracts.md, section 2).
    monthly_ai_quota_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    created_by: Mapped[str | None] = ref("users.user_id", ondelete="SET NULL")
    created_at: Mapped[datetime] = mapped_column(default=now)

    seasons: Mapped[list["Season"]] = relationship(order_by="Season.label")


class Season(Base):
    __tablename__ = "seasons"
    __table_args__ = (UniqueConstraint("team_id", "label"),)

    season_id: Mapped[str] = key()
    team_id: Mapped[str] = ref("teams.team_id")
    label: Mapped[str] = mapped_column(String(20))


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "team_id"), one_of("role", TEAM_ROLES))

    membership_id: Mapped[str] = key()
    user_id: Mapped[str] = ref("users.user_id")
    team_id: Mapped[str] = ref("teams.team_id")
    role: Mapped[str] = mapped_column(String(20))
    linked_player_id: Mapped[str | None] = ref("players.player_id", ondelete="SET NULL")
    created_at: Mapped[datetime] = mapped_column(default=now)

    user: Mapped[User] = relationship(back_populates="memberships")
    team: Mapped[Team] = relationship()


class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        one_of("role", TEAM_ROLES),
        one_of("status", ("pending", "accepted", "cancelled")),
    )

    invitation_id: Mapped[str] = key()
    team_id: Mapped[str] = ref("teams.team_id")
    invited_by: Mapped[str | None] = ref("users.user_id", ondelete="SET NULL")
    email: Mapped[str] = mapped_column(String(254), index=True)
    role: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=now)

    team: Mapped[Team] = relationship()


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    token_id: Mapped[str] = key()
    user_id: Mapped[str] = ref("users.user_id")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("team_id", "source", "source_match_id"),
        one_of("source", ("statsbomb", "metrica", "idsse", "upload", "sample")),
    )

    match_id: Mapped[str] = key()
    team_id: Mapped[str] = ref("teams.team_id")
    season_id: Mapped[str] = ref("seasons.season_id")
    source: Mapped[str] = mapped_column(String(20))
    source_match_id: Mapped[str]
    home_team: Mapped[str]
    away_team: Mapped[str]
    home_score: Mapped[int]
    away_score: Mapped[int]
    match_date: Mapped[date]
    has_tracking: Mapped[bool] = mapped_column(default=False)
    # Raised when the match data change; stored metrics of an older version are not used.
    data_version: Mapped[int] = mapped_column(default=1)

    season: Mapped[Season] = relationship()


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (one_of("status", ("queued", "running", "succeeded", "failed")),)

    job_id: Mapped[str] = key()
    team_id: Mapped[str] = ref("teams.team_id")
    requested_by: Mapped[str | None] = ref("users.user_id", ondelete="SET NULL")
    match_id: Mapped[str | None] = ref("matches.match_id", ondelete="SET NULL")
    season_id: Mapped[str] = ref("seasons.season_id")
    source: Mapped[str] = mapped_column(String(20))
    source_match_id: Mapped[str]
    title: Mapped[str] = mapped_column(String(500))
    match_date: Mapped[date]
    # What the loader needs: IDs of the source, or the teams and the type of the file.
    params: Mapped[dict] = mapped_column(Json)
    # An uploaded file, compressed, until its match is stored. Only read when asked for.
    file: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(default=0)
    error_message: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now)


class Player(Base):
    __tablename__ = "players"
    __table_args__ = (UniqueConstraint("team_id", "source", "source_player_id"),)

    player_id: Mapped[str] = key()
    # Null: a player of the shared pool of open data.
    team_id: Mapped[str | None] = ref("teams.team_id")
    source: Mapped[str] = mapped_column(String(20))
    source_player_id: Mapped[str]
    name: Mapped[str]


class Appearance(Base):
    __tablename__ = "appearances"
    __table_args__ = (
        UniqueConstraint("match_id", "player_id"),
        one_of("side", ("home", "away")),
    )

    appearance_id: Mapped[str] = key()
    match_id: Mapped[str] = ref("matches.match_id")
    player_id: Mapped[str] = ref("players.player_id")
    side: Mapped[str] = mapped_column(String(4))
    position: Mapped[str] = mapped_column(String(20))
    shirt_number: Mapped[int | None]
    line_up_order: Mapped[int]
    minutes_played: Mapped[int | None]  # null when the source has no line-ups

    player: Mapped[Player] = relationship()


class Event(Base):
    """One action. Metres on a 105 x 68 pitch, the team of the event attacks towards x = 105."""

    __tablename__ = "events"
    __table_args__ = (one_of("side", ("home", "away")),)

    event_id: Mapped[str] = key()
    match_id: Mapped[str] = ref("matches.match_id")
    player_id: Mapped[str | None] = ref("players.player_id", ondelete="SET NULL")
    # Who receives a completed pass; needed for the pass network (FR-20).
    recipient_id: Mapped[str | None] = ref("players.player_id", ondelete="SET NULL")
    side: Mapped[str] = mapped_column(String(4))
    period: Mapped[int]
    minute: Mapped[int]
    second: Mapped[int] = mapped_column(default=0)
    type: Mapped[str] = mapped_column(String(30))
    outcome: Mapped[str | None] = mapped_column(String(30))
    x: Mapped[float | None]
    y: Mapped[float | None]
    end_x: Mapped[float | None]
    end_y: Mapped[float | None]
    body_part: Mapped[str | None] = mapped_column(String(20))
    situation: Mapped[str | None] = mapped_column(String(20))
    xg: Mapped[float | None]


class MetricResult(Base):
    __tablename__ = "metric_results"
    __table_args__ = (UniqueConstraint("match_id", "scope", "scope_ref"),)

    result_id: Mapped[str] = key()
    match_id: Mapped[str] = ref("matches.match_id")
    scope: Mapped[str] = mapped_column(String(10))
    scope_ref: Mapped[str] = mapped_column(String(64), default="")
    metrics: Mapped[dict] = mapped_column(Json)
    data_version: Mapped[int]
    xg_model_version: Mapped[str | None] = mapped_column(String(50))
    computed_at: Mapped[datetime] = mapped_column(default=now)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (one_of("type", ("post_match", "scouting")),)

    report_id: Mapped[str] = key()
    team_id: Mapped[str] = ref("teams.team_id")
    created_by: Mapped[str | None] = ref("users.user_id", ondelete="SET NULL")
    type: Mapped[str] = mapped_column(String(20))
    opponent_name: Mapped[str | None]
    sections: Mapped[dict] = mapped_column(Json)
    shared_with_players: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


class ReportMatch(Base):
    __tablename__ = "report_matches"

    report_id: Mapped[str] = mapped_column(
        ForeignKey("reports.report_id", ondelete="CASCADE"), primary_key=True
    )
    match_id: Mapped[str] = mapped_column(
        ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True, index=True
    )


class AiUsage(Base):
    """One call of a model, with the columns proposed in docs/contracts.md, section 2."""

    __tablename__ = "ai_usage"

    attempt_id: Mapped[str] = key()
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    attempt_no: Mapped[int]
    # No foreign keys: the evaluation uses the reserved team and user "evaluation".
    team_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(20))
    model: Mapped[str]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger)
    cost_estimated: Mapped[bool]
    latency_ms: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    error_kind: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(index=True)
