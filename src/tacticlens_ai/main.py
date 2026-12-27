"""The HTTP service of the AI platform layer.

Start it with ``uvicorn --factory tacticlens_ai.main:create_app``. Everything
the service needs is built once, when it starts: a configuration that cannot
work stops the start instead of failing at the first request.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI

from tacticlens_ai import __version__
from tacticlens_ai.api.assistant import router as assistant_router
from tacticlens_ai.api.errors import install_error_handlers
from tacticlens_ai.api.ops import CountRequests
from tacticlens_ai.api.ops import router as ops_router
from tacticlens_ai.assistant import AssistantConfig, AssistantService, load_assistant_config
from tacticlens_ai.auth import AuthProvider, build_auth_provider
from tacticlens_ai.gateway import Gateway, build_gateway, load_gateway_config
from tacticlens_ai.observability import Monitoring, build_monitoring
from tacticlens_ai.observability.events import Observers
from tacticlens_ai.observability.tracing import LangfuseTracing
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools import load_metrics_provider

LINK_AGAIN_SECONDS = 60.0


async def _link_prompt(
    tracing: LangfuseTracing, config: AssistantConfig, stopping: asyncio.Event
) -> None:
    """Look for the copy of the prompt in Langfuse until it is there or the service stops.

    It may be published while the service runs, and Langfuse may be away for a while.
    """
    while not await asyncio.to_thread(tracing.link_prompt, config.prompt, config.system_prompt):
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stopping.wait(), LINK_AGAIN_SECONDS)
        if stopping.is_set():
            return


def build_app(
    *,
    auth_provider: AuthProvider,
    assistant: AssistantService,
    gateway: Gateway,
    monitoring: Monitoring,
) -> FastAPI:
    """The routes, error handlers and monitoring around parts that already exist."""
    observers = Observers(monitoring.observers)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stopping = asyncio.Event()
        linking = None
        if monitoring.tracing is not None:
            # Beside the start and not before it: the service does not wait for Langfuse.
            linking = asyncio.create_task(
                _link_prompt(monitoring.tracing, assistant.config, stopping)
            )
        yield
        stopping.set()
        if linking is not None:
            await linking
        await asyncio.to_thread(observers.close)

    app = FastAPI(
        title="TacticLens AI platform",
        version=__version__,
        description="LLM gateway and analyst assistant of TacticLens.",
        lifespan=lifespan,
    )
    install_error_handlers(app)
    app.state.auth_provider = auth_provider
    app.state.assistant = assistant
    app.state.gateway = gateway
    app.state.monitoring = monitoring
    app.include_router(assistant_router)
    app.include_router(ops_router)
    app.add_middleware(CountRequests, observer=observers)
    return app


def create_app(settings: Settings | None = None) -> FastAPI:
    """The service as the settings describe it (environment and ``.env`` by default)."""
    settings = settings or Settings()
    metrics_provider = load_metrics_provider(settings.metrics_provider)
    models = load_gateway_config(settings.gateway_config).models.values()
    monitoring = build_monitoring(settings, models=(model.litellm_model for model in models))
    gateway = build_gateway(settings, observers=monitoring.observers)
    assistant = AssistantService(
        gateway=gateway,
        provider=metrics_provider,
        config=load_assistant_config(settings.assistant_config),
        observers=monitoring.observers,
    )
    app = build_app(
        auth_provider=build_auth_provider(settings),
        assistant=assistant,
        gateway=gateway,
        monitoring=monitoring,
    )
    app.state.metrics_provider = metrics_provider
    return app
