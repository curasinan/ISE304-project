"""The HTTP service of the AI platform layer.

Start it with ``uvicorn --factory tacticlens_ai.main:create_app``. Everything
the service needs is built once, when it starts: a configuration that cannot
work stops the start instead of failing at the first request.
"""

from fastapi import FastAPI

from tacticlens_ai import __version__
from tacticlens_ai.api.assistant import router as assistant_router
from tacticlens_ai.api.errors import install_error_handlers
from tacticlens_ai.assistant import AssistantService, load_assistant_config
from tacticlens_ai.auth import AuthProvider, build_auth_provider
from tacticlens_ai.gateway import build_gateway
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools import load_metrics_provider


def build_app(*, auth_provider: AuthProvider, assistant: AssistantService) -> FastAPI:
    """The routes and error handlers around parts that already exist."""
    app = FastAPI(
        title="TacticLens AI platform",
        version=__version__,
        description="LLM gateway and analyst assistant of TacticLens.",
    )
    install_error_handlers(app)
    app.state.auth_provider = auth_provider
    app.state.assistant = assistant
    app.include_router(assistant_router)
    return app


def create_app(settings: Settings | None = None) -> FastAPI:
    """The service as the settings describe it (environment and ``.env`` by default)."""
    settings = settings or Settings()
    metrics_provider = load_metrics_provider(settings.metrics_provider)
    assistant = AssistantService(
        gateway=build_gateway(settings),
        provider=metrics_provider,
        config=load_assistant_config(settings.assistant_config),
    )
    app = build_app(auth_provider=build_auth_provider(settings), assistant=assistant)
    app.state.metrics_provider = metrics_provider
    return app
