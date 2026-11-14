"""Small outer StateGraph: inner create_agent -> conditional finalization."""

from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from typing_extensions import NotRequired, TypedDict

from .agent import ArchitectureType, create_simple_fact_checker
from fact_checker.capabilities.bootstrap import App
from .prompts import FINALIZATION_FALLBACK_MESSAGE, GRAPH_FINALIZATION_PROMPT
from fact_checker.core.logger import get_logger

logger = get_logger(__name__)

class CheckerState(TypedDict):
    messages: list[BaseMessage]
    model_call_count: NotRequired[int]
    budget_exhausted: NotRequired[bool]
    finalized_after_limit: NotRequired[bool]


def route_after_agent(state: CheckerState) -> Literal["finalize", "__end__"]:
    """Route only on the explicit middleware signal, never the AI message text."""
    return "finalize" if state.get("budget_exhausted", False) else END


def create_fact_checker_graph(model: BaseChatModel, app: App):
    """Compile a traceable parent workflow around the inner tool-calling agent."""
    agent = create_simple_fact_checker(
        model, app, architecture_type=ArchitectureType.GRAPH
    )

    def run_agent(
        state: CheckerState,
        config: RunnableConfig,
    ) -> dict:
        result = agent.invoke(
            {"messages": state["messages"]},
            # Middleware hooks and tool loops consume several graph steps per LLM call.
            # Keep recursion safety higher than the explicit 7-call model budget.
            config={**config, "recursion_limit": max(config.get("recursion_limit", 25), 80)},
        )
        return {
            "messages": result["messages"],
            "model_call_count": result.get("model_call_count", 0),
            "budget_exhausted": result.get("budget_exhausted", False),
        }

    def finalize(
        state: CheckerState,
        config: RunnableConfig,
    ) -> dict:
        question = next(
            (m.content for m in state["messages"] if isinstance(m, HumanMessage)),
            "Проверка утверждений",
        )
        evidence = [
            m.content for m in state["messages"] if isinstance(m, ToolMessage)
        ]
        try:
            response = model.invoke(
                [
                    SystemMessage(content=GRAPH_FINALIZATION_PROMPT),
                    HumanMessage(
                        content=f"Вопрос: {question}\nПолученные результаты инструментов: {evidence!r}"
                    ),
                ],
                config=config,
            )
            final_message = AIMessage(content=response.content)
        except Exception:
            logger.exception("Finalization model call failed")
            final_message = AIMessage(content=FINALIZATION_FALLBACK_MESSAGE)

        return {
            "messages": [*state["messages"], final_message],
            "finalized_after_limit": True,
        }

    builder = StateGraph(CheckerState)
    builder.add_node("agent", run_agent)
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges(
        "agent",
        route_after_agent,
        {"finalize": "finalize", END: END},
    )
    builder.add_edge("finalize", END)
    return builder.compile(name="fact_checker_workflow")
