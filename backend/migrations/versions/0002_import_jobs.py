"""Import jobs: what is imported, the uploaded file, and minutes that a source does not know."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("appearances") as table:
        table.alter_column("minutes_played", existing_type=sa.Integer(), nullable=True)
    # No version before this one wrote a job, so the new columns need no default.
    json = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
    with op.batch_alter_table("import_jobs") as table:
        table.add_column(sa.Column("season_id", sa.String(length=64), nullable=False))
        table.add_column(sa.Column("source", sa.String(length=20), nullable=False))
        table.add_column(sa.Column("source_match_id", sa.String(length=200), nullable=False))
        table.add_column(sa.Column("title", sa.String(length=500), nullable=False))
        table.add_column(sa.Column("match_date", sa.Date(), nullable=False))
        table.add_column(sa.Column("params", json, nullable=False))
        table.add_column(sa.Column("file", sa.LargeBinary(), nullable=True))
        table.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
        table.create_index(op.f("ix_import_jobs_season_id"), ["season_id"])
        table.create_foreign_key(
            op.f("fk_import_jobs_season_id"),
            "seasons",
            ["season_id"],
            ["season_id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    names = ("season_id", "source", "source_match_id", "title", "match_date", "params", "file")
    with op.batch_alter_table("import_jobs") as table:
        table.drop_constraint(op.f("fk_import_jobs_season_id"), type_="foreignkey")
        table.drop_index(op.f("ix_import_jobs_season_id"))
        for name in (*names, "updated_at"):
            table.drop_column(name)
    op.execute("DELETE FROM appearances WHERE minutes_played IS NULL")
    with op.batch_alter_table("appearances") as table:
        table.alter_column("minutes_played", existing_type=sa.Integer(), nullable=False)
