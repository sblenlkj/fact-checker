"""Optional Langfuse integration for compiled LangChain agents.

Provider credentials are passed explicitly, not assumed to be in os.environ.
"""

from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from langgraph.graph.state import CompiledStateGraph

from fact_checker.core.config import LangfuseSettings


def configure_langfuse_tracing(
    graph: CompiledStateGraph,
    settings: LangfuseSettings,
) -> CompiledStateGraph:
    """Attach Langfuse callbacks only when the caller enabled tracing."""
    public_key = settings.public_key.get_secret_value()
    Langfuse(
        public_key=public_key,
        secret_key=settings.secret_key.get_secret_value(),
        base_url=settings.base_url,
    )
    return graph.with_config({"callbacks": [CallbackHandler(public_key=public_key)]})
