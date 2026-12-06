"""LangGraph Dev exports: new single-company workflow, legacy workflow and Worker variants."""

from langchain_core.language_models import BaseChatModel

from fact_checker.adapters.outbound.llm.gigachat import create_gigachat_chat_model
from fact_checker.adapters.outbound.llm.ollama import create_ollama_chat_model
from fact_checker.adapters.outbound.observability.langfuse import (
    configure_langfuse_tracing,
)
from fact_checker.agents.main_graph.legacy_workflow import (
    create_main_graph as create_legacy_workflow,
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
_app = create_app()

graph = _create_dev_graph(_model, _settings)
graph_unavailable = _create_dev_graph(
    _model, _settings, company_knowledge_unavailable=True
)
graph_prompt_injected = _create_dev_graph(
    _model, _settings, company_knowledge_prompt_injected=True
)

# New HW2 entrypoint: one QueryPlan and one Company Worker for «Лепесток».
verification_workflow = create_verification_workflow(_model, _app)
verification_workflow_prompt_injected = create_verification_workflow(
    _model, create_app(company_knowledge_prompt_injected=True)
)
# Keep the conventional export name stable for LangGraph Dev clients.
main_graph = verification_workflow

# Historical 1–3-company implementation, retained for comparison/regression.
legacy_graph = create_legacy_workflow(_model, _app)

if _settings.tracing_enabled:
    _tracing = _settings.tracing_settings
    if isinstance(_tracing, LangfuseSettings):
        verification_workflow = configure_langfuse_tracing(
            verification_workflow, _tracing
        )
        verification_workflow_prompt_injected = configure_langfuse_tracing(
            verification_workflow_prompt_injected, _tracing
        )
        main_graph = verification_workflow
        legacy_graph = configure_langfuse_tracing(legacy_graph, _tracing)
    else:
        raise TypeError("Unexpected tracing settings")
