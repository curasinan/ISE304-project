from fastapi import FastAPI
from sqlalchemy import text

from app import errors
from app.db import make_engine
from app.deps import Db
from app.routers import admin, auth, imports, matches, reports, scouting, teams
from app.settings import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="TacticLens API",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)
    errors.install(app)
    for module in (auth, teams, matches, imports, reports, scouting, admin):
        app.include_router(module.router)

    @app.get("/api/health", tags=["health"])
    def health(db: Db) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
