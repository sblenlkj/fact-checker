"""LangGraph Studio exports for the verification workflow and Company Worker."""

from langchain_core.language_models import BaseChatModel

from fact_checker.adapters.outbound.llm.gigachat import create_gigachat_chat_model
from fact_checker.adapters.outbound.llm.ollama import create_ollama_chat_model
from fact_checker.adapters.outbound.llm.openrouter import create_openrouter_chat_model
from fact_checker.adapters.outbound.observability.langfuse import (
    configure_langfuse_tracing,
)
from fact_checker.agents.main_graph.verification_workflow import (
    create_verification_workflow,
)
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph
from fact_checker.capabilities.bootstrap import create_app
from fact_checker.core.config import (
    GigaChatSettings,
    LangfuseSettings,
    OllamaSettings,
    OpenRouterSettings,
    Settings,
    get_settings,
)


def _create_model(settings: Settings) -> BaseChatModel:
    llm_settings = settings.llm_settings
    if isinstance(llm_settings, GigaChatSettings):
        return create_gigachat_chat_model(llm_settings)
    if isinstance(llm_settings, OllamaSettings):
        return create_ollama_chat_model(llm_settings)
    if isinstance(llm_settings, OpenRouterSettings):
        return create_openrouter_chat_model(llm_settings)
    raise TypeError(f"Unsupported LLM settings: {type(llm_settings).__name__}")


_settings = get_settings()
_model = _create_model(_settings)
_app = create_app()

verification_workflow = create_verification_workflow(_model, _app)
company_worker = create_fact_checker_graph(_model, _app).with_config(
    {
        "run_name": "company_worker",
        "tags": ["fact-checker", "company-worker"],
    }
)

if _settings.tracing_enabled:
    _tracing = _settings.tracing_settings
    if isinstance(_tracing, LangfuseSettings):
        verification_workflow = configure_langfuse_tracing(
            verification_workflow, _tracing
        )
        company_worker = configure_langfuse_tracing(company_worker, _tracing)
    else:
        raise TypeError("Unexpected tracing settings")
