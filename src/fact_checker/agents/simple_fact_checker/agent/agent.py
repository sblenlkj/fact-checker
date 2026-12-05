"""Inner tool-calling agent; the enclosing StateGraph owns budget finalization."""

import json
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ToolCallRequest,
    ToolErrorMiddleware,
    after_model,
    before_model,
)
from langchain_core.language_models import BaseChatModel
from langgraph.runtime import Runtime
from pydantic import ValidationError
from typing_extensions import NotRequired

from fact_checker.capabilities.base_exceptions import CapabilityError
from fact_checker.capabilities.bootstrap import App
from fact_checker.core.logger import get_logger

from .constants import AGENT_MODEL_CALL_LIMIT
from .context import CompanyContext
from .prompts import SYSTEM_PROMPT
from .tools import create_tools

logger = get_logger(__name__)


class BudgetState(AgentState):
    model_call_count: NotRequired[int]
    budget_exhausted: NotRequired[bool]


@before_model(state_schema=BudgetState, can_jump_to=["end"])
def check_model_budget(
    state: BudgetState, runtime: Runtime[CompanyContext]
) -> dict[str, Any] | None:
    """Stop inner tool loop at the configured call limit."""
    if state.get("model_call_count", 0) >= AGENT_MODEL_CALL_LIMIT:
        return {"budget_exhausted": True, "jump_to": "end"}
    return None


@after_model(state_schema=BudgetState)
def count_model_call(
    state: BudgetState, runtime: Runtime[CompanyContext]
) -> dict[str, int]:
    return {"model_call_count": state.get("model_call_count", 0) + 1}


def _tool_error_message(exc: Exception, request: ToolCallRequest) -> str:
    """Capability failures are structured; unexpected errors are not disclosed."""
    if isinstance(exc, CapabilityError):
        code, message, retryable = exc.code, str(exc), exc.retryable
    elif isinstance(exc, ValidationError):
        code, message, retryable = (
            "INVALID_ARGUMENT", "Некорректные аргументы инструмента.", False
        )
    else:
        logger.error(
            "Unexpected failure in tool %s",
            request.tool_call["name"],
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        code, message, retryable = (
            "INTERNAL_ERROR", "Инструмент не смог выполнить запрос.", False
        )
    return json.dumps(
        {"error": {"code": code, "message": message, "retryable": retryable}},
        ensure_ascii=False,
    )


def create_simple_fact_checker(model: BaseChatModel, app: App):
    """Reusable inner create_agent with per-invocation company scope."""
    middleware: list[AgentMiddleware[BudgetState, CompanyContext]] = [
        cast(AgentMiddleware[BudgetState, CompanyContext], check_model_budget),
        cast(AgentMiddleware[BudgetState, CompanyContext], count_model_call),
        cast(
            AgentMiddleware[BudgetState, CompanyContext],
            ToolErrorMiddleware(on_error=_tool_error_message),
        ),
    ]
    return create_agent(
        model=model,
        tools=create_tools(app),
        system_prompt=SYSTEM_PROMPT,
        middleware=middleware,
        context_schema=CompanyContext,
        name="company_fact_checker",
    )
