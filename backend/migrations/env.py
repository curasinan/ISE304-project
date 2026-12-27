from alembic import context

from app.db import make_engine
from app.models import Base, UtcDateTime
from app.settings import get_settings

if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

# The tests hand over their own connection; otherwise DATABASE_URL is used.
connection = context.config.attributes.get("connection")


def render_item(kind, obj, _context):
    """Migrations do not import the application, which changes after they were written."""
    if kind == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run(conn) -> None:
    context.configure(
        connection=conn,
        target_metadata=Base.metadata,
        render_item=render_item,
        render_as_batch=conn.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


if connection is not None:
    run(connection)
else:
    with make_engine(get_settings().database_url).connect() as conn:
        run(conn)
