"""Build the same tool-calling agent with interchangeable budget strategies.

B (default): stop on budget exhaustion and let the enclosing StateGraph finalize.
A (standalone): use the eighth model call for an in-agent, tool-free final answer.
"""

import json
from enum import Enum, unique
from collections.abc import Awaitable, Callable
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
    ToolErrorMiddleware,
    after_model,
    before_model,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langgraph.runtime import Runtime
from pydantic import ValidationError
from typing_extensions import NotRequired

from fact_checker.capabilities.base_exceptions import CapabilityError
from fact_checker.core.logger import get_logger

from fact_checker.capabilities.bootstrap import App
from .prompts import SYSTEM_PROMPT, STANDALONE_FINALIZATION_PROMPT
from .tools import create_tools
from .constants import AGENT_MODEL_CALL_LIMIT, TOTAL_MODEL_CALL_LIMIT

logger = get_logger(__name__)

@unique
class ArchitectureType(str, Enum):
    ONLY_AGENT = "only_agent"
    GRAPH = "graph"

class BudgetState(AgentState):
    """Structured budget fields shared by both execution strategies."""

    model_call_count: NotRequired[int]
    budget_exhausted: NotRequired[bool]
    finalized_after_limit: NotRequired[bool]


@before_model(state_schema=BudgetState, can_jump_to=["end"])
def check_model_budget(
    state: BudgetState, runtime: Runtime[None]
) -> dict[str, Any] | None:
    """B: exit the inner agent before the eighth call; outer graph handles final."""
    if state.get("model_call_count", 0) >= AGENT_MODEL_CALL_LIMIT:
        return {"budget_exhausted": True, "jump_to": "end"}
    return None


@after_model(state_schema=BudgetState)
def count_model_call(
    state: BudgetState, runtime: Runtime[None]
) -> dict[str, int]:
    """Count actual completed calls in the agent loop (including A's final)."""
    return {"model_call_count": state.get("model_call_count", 0) + 1}


class StandaloneFinalizationMiddleware(AgentMiddleware[BudgetState, None]):
    """Reserve the eighth model call for a final answer, synchronously or async."""

    state_schema = BudgetState

    @staticmethod
    def _prepare_request(request: ModelRequest[None]) -> ModelRequest[None]:
        if request.state.get("model_call_count", 0) < AGENT_MODEL_CALL_LIMIT:
            return request

        return request.override(
            system_message=SystemMessage(content=STANDALONE_FINALIZATION_PROMPT),
            tools=[],
            # tool_choice="none",
        )

    def wrap_model_call(
        self,
        request: ModelRequest[None],
        handler: Callable[[ModelRequest[None]], ModelResponse],
    ) -> ModelResponse:
        return handler(self._prepare_request(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[None],
        handler: Callable[[ModelRequest[None]], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        return await handler(self._prepare_request(request))


@after_model(state_schema=BudgetState, can_jump_to=["end"])
def stop_after_standalone_finalization(
    state: BudgetState, runtime: Runtime[None]
) -> dict[str, Any] | None:
    """A: force END after the reserved model response; no further tool loop."""
    if state.get("model_call_count", 0) >= TOTAL_MODEL_CALL_LIMIT:
        return {
            "budget_exhausted": True,
            "finalized_after_limit": True,
            "jump_to": "end",
        }
    return None


# The after_model hooks execute in reverse registration order:
# count_model_call runs first, then stop_after_standalone_finalization.
GRAPH_BUDGET_MIDDLEWARE = (
    check_model_budget,
    count_model_call,
)
STANDALONE_BUDGET_MIDDLEWARE = (
    StandaloneFinalizationMiddleware(),
    stop_after_standalone_finalization,
    count_model_call,
)


def _tool_error_message(exc: Exception, request: ToolCallRequest) -> str:
    """Preserve safe capability errors; hide unexpected details from the LLM."""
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


def create_simple_fact_checker(
    model: BaseChatModel,
    app: App,
    *,
    architecture_type: ArchitectureType = ArchitectureType.GRAPH,
):
    """Build the same agent for standalone (A) or outer-graph (B) execution.

    ``only_agent`` reserves its last model call for finalization;
    ``graph`` stops after tools so the outer StateGraph can finalize.
    """
    if architecture_type is ArchitectureType.ONLY_AGENT:
        budget_middleware = STANDALONE_BUDGET_MIDDLEWARE
    elif architecture_type is ArchitectureType.GRAPH:
        budget_middleware = GRAPH_BUDGET_MIDDLEWARE
    else:
        raise ValueError(f"Unsupported architecture_type: {architecture_type!r}")

    # Middleware does not use runtime dependencies; only tools close over services.
    # ToolErrorMiddleware does not read or mutate BudgetState.
    typed_middleware: list[AgentMiddleware[BudgetState, None]] = [
        *budget_middleware,
        cast(
            AgentMiddleware[BudgetState, None],
            ToolErrorMiddleware[None, Any](on_error=_tool_error_message),
        ),
    ]

    return create_agent(
        model=model,
        tools=create_tools(app),
        system_prompt=SYSTEM_PROMPT,
        middleware=typed_middleware,
        name="simple_fact_checker",
    )
