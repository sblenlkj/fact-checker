"""Company Worker: inner tool-calling agent, budget fallback, typed result.

The parent Planner/dispatcher is deliberately NOT implemented here.
"""

import json
from typing import Any, Literal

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
from langgraph.runtime import Runtime
from typing_extensions import NotRequired, TypedDict

from fact_checker.capabilities.bootstrap import App
from fact_checker.core.logger import get_logger

from ..agent.agent import create_simple_fact_checker
from ..agent.context import CompanyContext
from .contracts import CompanyResult, CompanyTask, VerificationDraft
from .evidence_service import collect_evidence, insufficient_result, validate_draft
from .prompts import FINALIZATION_FALLBACK_MESSAGE, GRAPH_FINALIZATION_PROMPT, STRUCTURED_VERDICT_PROMPT
from .constants import DEFAULT_RECURSION_LIMIT

logger = get_logger(__name__)

class CheckerState(TypedDict):
    # Legacy HW1 graph invocation may supply messages without a task.
    messages: NotRequired[list[BaseMessage]]
    task: NotRequired[CompanyTask | dict[str, Any]]
    model_call_count: NotRequired[int]
    budget_exhausted: NotRequired[bool]
    finalized_after_limit: NotRequired[bool]
    company_result: NotRequired[CompanyResult]


def route_after_agent(
    state: CheckerState,
) -> Literal["finalize_on_budget", "build_company_result", "__end__"]:
    """Routing depends on explicit state, never natural-language LLM text."""
    if state.get("budget_exhausted", False):
        return "finalize_on_budget"
    if state.get("task") is not None:
        return "build_company_result"
    return END


def _task_from_state(state: CheckerState) -> CompanyTask:
    return CompanyTask.model_validate(state["task"])


def _initial_messages(state: CheckerState) -> list[BaseMessage]:
    task = state.get("task")
    if task is None:
        return state["messages"]
    parsed = CompanyTask.model_validate(task)
    numbered = "\n".join(
        (
            f"- [{claim.claim_id}] {claim.text}"
            + (
                f"\n  Вопрос для проверки: {claim.verification_question}"
                if claim.verification_question
                else ""
            )
        )
        for claim in parsed.claims
    )
    return [
        HumanMessage(
            content=(
                "Проверь только следующие утверждения о компании "
                f"{parsed.company_id}, используя инструменты. "
                "Сохраняй соответствие claim_id и текста:\n" + numbered
            )
        )
    ]


def _runtime_company_id(runtime: Runtime[CompanyContext]) -> str | None:
    context = runtime.context
    if context is None:
        return None
    if isinstance(context, dict):
        return context.get("company_id")
    return context.company_id


def create_fact_checker_graph(model: BaseChatModel, app: App):
    """Compile one reusable worker with a typed per-company output."""
    agent = create_simple_fact_checker(model, app)

    def run_agent(
        state: CheckerState,
        config: RunnableConfig,
        runtime: Runtime[CompanyContext],
    ) -> dict:
        if state.get("task") is not None:
            task = _task_from_state(state)
            if _runtime_company_id(runtime) != task.company_id:
                raise ValueError("CompanyTask requires matching explicit CompanyContext")
        result = agent.invoke(
            {"messages": _initial_messages(state)},
            context=runtime.context,
            config=config,
        )
        return {
            "messages": result["messages"],
            "model_call_count": result.get("model_call_count", 0),
            "budget_exhausted": result.get("budget_exhausted", False),
        }

    def finalize_on_budget(
        state: CheckerState,
        config: RunnableConfig,
    ) -> dict:
        """No further model calls for structured tasks on an exhausted budget."""
        if state.get("task") is not None:
            task = _task_from_state(state)
            evidence, _ = collect_evidence(state["messages"], task.company_id)
            return {
                "company_result": insufficient_result(
                    task, evidence, error_code="BUDGET_EXHAUSTED"
                ),
                "finalized_after_limit": True,
            }

        # HW1 compatibility path: preserve a readable answer for message-only runs.
        question = next(
            (m.content for m in state["messages"] if isinstance(m, HumanMessage)),
            "Проверка утверждений",
        )
        observed = [
            m.content for m in state["messages"] if isinstance(m, ToolMessage)
        ]
        try:
            response = model.invoke(
                [
                    SystemMessage(content=GRAPH_FINALIZATION_PROMPT),
                    HumanMessage(
                        content=f"Вопрос: {question}\nРезультаты инструментов: {observed!r}"
                    ),
                ],
                config=config,
            )
            final = AIMessage(content=response.content)
        except Exception:
            logger.exception("Budget finalization model call failed")
            final = AIMessage(content=FINALIZATION_FALLBACK_MESSAGE)
        return {
            "messages": [*state["messages"], final],
            "finalized_after_limit": True,
        }

    def build_company_result(
        state: CheckerState,
        config: RunnableConfig,
    ) -> dict:
        """Request a typed verdict draft and validate every reference in Python."""
        task = _task_from_state(state)
        evidence, tool_error = collect_evidence(state["messages"], task.company_id)
        if not evidence:
            return {
                "company_result": insufficient_result(
                    task, evidence, error_code=tool_error or "NO_EVIDENCE"
                )
            }

        data = {
            "company_id": task.company_id,
            "claims": [claim.model_dump() for claim in task.claims],
            "evidence": [block.model_dump() for block in evidence],
        }
        try:
            draft = model.with_structured_output(VerificationDraft).invoke(
                [
                    SystemMessage(content=STRUCTURED_VERDICT_PROMPT),
                    HumanMessage(
                        content=json.dumps(data, ensure_ascii=False, default=str)
                    ),
                ],
                config=config,
            )
            validated = VerificationDraft.model_validate(draft)
            result = validate_draft(task, evidence, validated)
        except Exception:
            logger.exception("Structured verdict generation/validation failed")
            result = insufficient_result(
                task, evidence, error_code="VERDICT_UNAVAILABLE"
            )
        return {"company_result": result}

    builder = StateGraph(CheckerState, context_schema=CompanyContext)
    builder.add_node("agent", run_agent)
    builder.add_node("finalize_on_budget", finalize_on_budget)
    builder.add_node("build_company_result", build_company_result)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "finalize_on_budget": "finalize_on_budget",
            "build_company_result": "build_company_result",
            END: END,
        },
    )
    builder.add_edge("finalize_on_budget", END)
    builder.add_edge("build_company_result", END)
    return builder.compile(name="company_fact_checker").with_config(
        {"recursion_limit": DEFAULT_RECURSION_LIMIT}
    )
