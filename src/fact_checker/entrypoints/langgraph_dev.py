"""LangGraph Dev exports: two architectures × two service configurations.

Services are bound into tools via closures during graph construction. Studio
inputs contain only serializable agent state; no runtime service injection.
"""

from langchain_core.language_models import BaseChatModel

from fact_checker.adapters.outbound.llm.gigachat import create_gigachat_chat_model
from fact_checker.adapters.outbound.llm.ollama import create_ollama_chat_model
from fact_checker.adapters.outbound.observability.langfuse import (
    configure_langfuse_tracing,
)
from fact_checker.agents.simple_fact_checker.agent import (
    ArchitectureType,
    create_simple_fact_checker,
)
from fact_checker.capabilities.bootstrap import create_app
from fact_checker.agents.simple_fact_checker.graph import create_fact_checker_graph
from fact_checker.core.config import (
    GigaChatSettings,
    LangfuseSettings,
    OllamaSettings,
    Settings,
    get_settings,
)


def _create_model(settings: Settings) -> BaseChatModel:
    """Create the configured LLM using the existing provider adapters."""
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
    architecture_type: ArchitectureType,
    company_knowledge_unavailable: bool,
):
    """Create the actual agent/graph with a fixed service configuration."""
    app = create_app(
        company_knowledge_unavailable=company_knowledge_unavailable
    )
    if architecture_type is ArchitectureType.ONLY_AGENT:
        graph = create_simple_fact_checker(
            model, app, architecture_type=ArchitectureType.ONLY_AGENT
        )
    elif architecture_type is ArchitectureType.GRAPH:
        graph = create_fact_checker_graph(model, app)
    else:
        raise ValueError(f"Unsupported architecture: {architecture_type!r}")

    if settings.tracing_enabled:
        tracing = settings.tracing_settings
        if isinstance(tracing, LangfuseSettings):
            graph = configure_langfuse_tracing(graph, tracing)
        else:
            raise TypeError("Unexpected tracing settings")

    name = "graph" if architecture_type is ArchitectureType.GRAPH else "only_agent"
    if company_knowledge_unavailable:
        name += "_unavailable"
    return graph.with_config(
        {
            "run_name": name,
            "tags": ["fact-checker", architecture_type.value],
            "metadata": {
                "architecture_type": architecture_type.value,
                "company_knowledge_unavailable": company_knowledge_unavailable,
            },
        }
    )


_settings = get_settings()
_model = _create_model(_settings)

only_agent = _create_dev_graph(
    _model,
    _settings,
    architecture_type=ArchitectureType.ONLY_AGENT,
    company_knowledge_unavailable=False,
)
only_agent_unavailable = _create_dev_graph(
    _model,
    _settings,
    architecture_type=ArchitectureType.ONLY_AGENT,
    company_knowledge_unavailable=True,
)
graph = _create_dev_graph(
    _model,
    _settings,
    architecture_type=ArchitectureType.GRAPH,
    company_knowledge_unavailable=False,
)
graph_unavailable = _create_dev_graph(
    _model,
    _settings,
    architecture_type=ArchitectureType.GRAPH,
    company_knowledge_unavailable=True,
)
