"""HTTP composition root: explicit dependencies and resource lifetime."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import partial
from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph.state import CompiledStateGraph

from fact_checker.adapters.outbound.graph.langgraph_adapter import LangGraphAdapter
from fact_checker.adapters.outbound.persistence.sqlite_store import SQLiteStore
from fact_checker.adapters.outbound.security.argon2 import Argon2PasswordHasher
from fact_checker.application.services.auth_service import AuthService
from fact_checker.application.services.session_service import SessionService
from fact_checker.api.app import ApiContainer
from fact_checker.api.settings import ApiSettings
from fact_checker.api.app import create_api_app

GraphFactory = Callable[[BaseCheckpointSaver], CompiledStateGraph]


def create_graph(
    checkpointer: BaseCheckpointSaver,
    *,
    fixture_mode: Literal["normal", "unavailable", "injected"] = "normal",
) -> CompiledStateGraph:
    # Import and initialize provider-specific dependencies only during lifespan.
    # For tests I use a different graph factory that doesn't require LLMs, so I don't want to import these at the top level.

    from fact_checker.adapters.outbound.llm.gigachat import create_gigachat_chat_model
    from fact_checker.adapters.outbound.llm.ollama import create_ollama_chat_model
    from fact_checker.adapters.outbound.llm.openrouter import create_openrouter_chat_model
    from fact_checker.agents.main_graph.verification_workflow import (
        create_verification_workflow,
    )
    from fact_checker.capabilities.bootstrap import create_app
    from fact_checker.core.config import GigaChatSettings, OllamaSettings, OpenRouterSettings, get_settings

    settings = get_settings()
    llm_settings = settings.llm_settings
    if isinstance(llm_settings, GigaChatSettings):
        model = create_gigachat_chat_model(llm_settings)
    elif isinstance(llm_settings, OllamaSettings):
        model = create_ollama_chat_model(llm_settings)
    elif isinstance(llm_settings, OpenRouterSettings):
        model = create_openrouter_chat_model(llm_settings)
    else:
        raise TypeError("Unsupported LLM provider")

    capabilities = create_app(
        company_knowledge_unavailable=fixture_mode == "unavailable",
        company_knowledge_prompt_injected=fixture_mode == "injected",
    )
    graph = create_verification_workflow(
        model, capabilities, checkpointer=checkpointer
    )

    if settings.tracing_enabled:
        if settings.tracing_settings is None:
            raise RuntimeError(
                "Tracing is enabled, but tracing settings were not initialized"
            )
        from fact_checker.adapters.outbound.observability.langfuse import (
            configure_langfuse_tracing,
        )

        graph = configure_langfuse_tracing(graph, settings.tracing_settings)

    return graph


@contextmanager
def bootstrap(settings: ApiSettings, graph_factory: GraphFactory) -> Generator[ApiContainer, None, None]:
    settings.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
    store = SQLiteStore(settings.app_db_path)
    passwords = Argon2PasswordHasher()
    with SqliteSaver.from_conn_string(str(settings.checkpoint_db_path)) as saver:
        graph = LangGraphAdapter(graph_factory(saver))
        yield ApiContainer(
            settings=settings,
            auth=AuthService(store, passwords),
            sessions=SessionService(graph, store),
        )


def production_bootstrap():
    settings = ApiSettings()
    return bootstrap(
        settings=settings,
        graph_factory=partial(create_graph, fixture_mode=settings.fixture_mode),
    )


app = create_api_app(bootstrap=production_bootstrap)


if __name__ == "__main__":
    import uvicorn

    settings = ApiSettings()
    uvicorn.run(app, host=settings.host, port=settings.port, workers=1)
