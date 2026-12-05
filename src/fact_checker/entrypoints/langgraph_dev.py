"""LangGraph Dev: full workflow plus standalone Company Worker and test variants."""

from langchain_core.language_models import BaseChatModel

from fact_checker.adapters.outbound.llm.gigachat import create_gigachat_chat_model
from fact_checker.adapters.outbound.llm.ollama import create_ollama_chat_model
from fact_checker.adapters.outbound.observability.langfuse import (
    configure_langfuse_tracing,
)
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph
from fact_checker.agents.main_graph.graph import create_main_graph
from fact_checker.capabilities.bootstrap import create_app
from fact_checker.core.config import (
    GigaChatSettings,
    LangfuseSettings,
    OllamaSettings,
    Settings,
    get_settings,
)


def _create_model(settings: Settings) -> BaseChatModel:
    llm_settings = settings.llm_settings
    if isinstance(llm_settings, GigaChatSettings):
        return create_gigachat_chat_model(llm_settings)
    if isinstance(llm_settings, OllamaSettings):
        return create_ollama_chat_model(llm_settings)
    raise TypeError(f"Unsupported LLM settings: {type(llm_settings).__name__}")


def _create_dev_graph(
    model: BaseChatModel,
    settings: Settings,
    *,
    company_knowledge_unavailable: bool = False,
    company_knowledge_prompt_injected: bool = False,
):
    app = create_app(
        company_knowledge_unavailable=company_knowledge_unavailable,
        company_knowledge_prompt_injected=company_knowledge_prompt_injected,
    )
    graph = create_fact_checker_graph(model, app)

    if settings.tracing_enabled:
        tracing = settings.tracing_settings
        if isinstance(tracing, LangfuseSettings):
            graph = configure_langfuse_tracing(graph, tracing)
        else:
            raise TypeError("Unexpected tracing settings")

    name = "graph"
    if company_knowledge_unavailable:
        name += "_unavailable"
    elif company_knowledge_prompt_injected:
        name += "_prompt_injected"
    return graph.with_config(
        {
            "run_name": name,
            "tags": ["fact-checker", "company-worker"],
            "metadata": {
                "company_knowledge_unavailable": company_knowledge_unavailable,
                "company_knowledge_prompt_injected": company_knowledge_prompt_injected,
            },
        }
    )


_settings = get_settings()
_model = _create_model(_settings)

graph = _create_dev_graph(_model, _settings)
graph_unavailable = _create_dev_graph(
    _model, _settings, company_knowledge_unavailable=True
)
graph_prompt_injected = _create_dev_graph(
    _model, _settings, company_knowledge_prompt_injected=True
)

# This is the main HW2 graph; the Worker exports remain useful for debugging.
main_graph = create_main_graph(_model, create_app())
if _settings.tracing_enabled:
    _tracing = _settings.tracing_settings
    if isinstance(_tracing, LangfuseSettings):
        main_graph = configure_langfuse_tracing(main_graph, _tracing)
    else:
        raise TypeError("Unexpected tracing settings")
