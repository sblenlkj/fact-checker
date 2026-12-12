"""Single-company verification workflow for «Лепесток».

Unlike legacy_workflow, this graph has one company-scoped worker and no fan-out.
The worker result goes directly to the Presentation Finalizer.
"""

import hashlib
import json
from typing import Any, Literal
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel
from typing_extensions import NotRequired, TypedDict

from fact_checker.agents.planner.contracts import QueryPlan
from fact_checker.agents.planner.query_planner import route_query
from fact_checker.agents.presentation_finalizer.agent import make_report_view
from fact_checker.agents.simple_fact_checker.agent.context import CompanyContext
from fact_checker.agents.simple_fact_checker.graph.contracts import (
    CompanyResult,
    CompanyTask,
)
from fact_checker.agents.simple_fact_checker.graph.evidence_service import (
    insufficient_result,
)
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph
from fact_checker.capabilities.bootstrap import App
from fact_checker.core.logger import get_logger

logger = get_logger(__name__)

class ApprovalDecision(BaseModel):
    action_id: str
    decision: Literal["approve", "reject", "comment"]
    comment: str | None = None


class VerificationInput(TypedDict):
    original_text: str


class VerificationWorkflowState(VerificationInput):
    router_action: NotRequired[Literal["verification", "direct_response"]]
    direct_response: NotRequired[str | None]
    plan: NotRequired[dict[str, Any] | None]
    feedback: NotRequired[str | None]
    review_count: NotRequired[int]
    action_id: NotRequired[str | None]
    plan_hash: NotRequired[str | None]
    decision: NotRequired[str | None]
    worker_messages: NotRequired[list[Any]]
    company_result: NotRequired[dict[str, Any] | None]
    final_report: NotRequired[CompanyResult | None]
    report_view: NotRequired[dict[str, Any] | None]
    run_status: NotRequired[str]


def _plan_hash(plan: QueryPlan) -> str:
    blob = json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _as_plan(state: VerificationWorkflowState) -> QueryPlan:
    return QueryPlan.model_validate(state["plan"])


def _validate_worker_result(task: CompanyTask, result: CompanyResult) -> CompanyResult:
    if result.company_id != task.company_id:
        raise ValueError("Worker returned a result for another company")
    expected = [claim.claim_id for claim in task.claims]
    verdicts = {claim.claim_id: claim for claim in result.claims}
    if set(verdicts) != set(expected) or len(result.claims) != len(expected):
        raise ValueError("Missing, duplicate, or foreign claim ID")
    evidence_ids = {block.evidence_id for block in result.evidence}
    if len(evidence_ids) != len(result.evidence):
        raise ValueError("Duplicate evidence ID")
    for verdict in result.claims:
        if not set(verdict.evidence_ids).issubset(evidence_ids):
            raise ValueError("Unknown evidence ID")
        if verdict.verdict != "INSUFFICIENT_EVIDENCE" and not verdict.evidence_ids:
            raise ValueError("Verdict without evidence")
    return CompanyResult(
        company_id=result.company_id,
        claims=[verdicts[claim_id] for claim_id in expected],
        evidence=result.evidence,
    )


def create_verification_workflow(
    model: BaseChatModel,
    app: App,
    *,
    worker_graph=None,
    checkpointer=None,
):
    """Build the single-company workflow; dependencies are injectable for tests."""
    worker = worker_graph if worker_graph is not None else create_fact_checker_graph(
        model, app
    )

    def query_router(
        state: VerificationWorkflowState, config: RunnableConfig
    ) -> dict:
        is_replanning = state.get("run_status") == "replanning"
        result = route_query(
            model,
            user_text=state["original_text"],
            feedback=state.get("feedback") if is_replanning else None,
            config=config,
        )
        # A new route must not expose data or approval from the previous turn.
        updates = {
            "router_action": result.type,
            "direct_response": None,
            "plan": None,
            "action_id": None,
            "plan_hash": None,
            "decision": None,
            "company_result": None,
            "final_report": None,
            "report_view": None,
            "worker_messages": [],
            "review_count": 0,
            "feedback": None,
        }
        if result.type == "direct_response":
            return {
                **updates,
                "direct_response": result.message,
                "run_status": "completed",
            }

        plan = result.plan
        assert plan is not None
        return {
            **updates,
            "plan": plan.model_dump(mode="json"),
            "action_id": "action_" + uuid4().hex,
            "plan_hash": _plan_hash(plan),
            "run_status": "awaiting_confirmation",
            "review_count": state.get("review_count", 0) + 1 if is_replanning else 1,
        }

    def route_action(
        state: VerificationWorkflowState,
    ) -> Literal["review_plan", "__end__"]:
        return "review_plan" if state["router_action"] == "verification" else END

    def review_plan(state: VerificationWorkflowState) -> dict:
        plan = _as_plan(state)
        action_id = state["action_id"]
        response = interrupt({
            "kind": "plan_approval",
            "action_id": action_id,
            "plan_hash": state["plan_hash"],
            "plan": plan.model_dump(mode="json"),
            "allowed_decisions": ["approve", "reject", "comment"],
        })
        decision = ApprovalDecision.model_validate(response)
        if decision.action_id != action_id:
            raise ValueError("Stale or mismatched action_id")
        if decision.decision == "approve" and plan.clarification_question:
            raise ValueError("Clarification required before approval")
        if decision.decision == "comment" and not (decision.comment or "").strip():
            raise ValueError("A comment is required to revise the plan")
        if decision.decision == "comment" and state.get("review_count", 0) >= 3:
            raise ValueError("Maximum plan revision count reached")
        return {
            "decision": decision.decision,
            "feedback": decision.comment.strip() if decision.comment else None,
            "run_status": (
                "approved" if decision.decision == "approve"
                else "rejected" if decision.decision == "reject"
                else "replanning"
            ),
        }

    def route_decision(
        state: VerificationWorkflowState,
    ) -> Literal["query_router", "company_worker", "__end__"]:
        if state["decision"] == "comment":
            return "query_router"
        if state["decision"] == "reject":
            return END
        return "company_worker"

    def company_worker(
        state: VerificationWorkflowState, config: RunnableConfig
    ) -> dict:
        task: CompanyTask = _as_plan(state).tasks[0]
        try:
            response = worker.invoke(
                {"task": task.model_dump(mode="json")},
                context=CompanyContext(company_id=task.company_id),
                config=config,
            )
            messages = response.get("messages") or []
            result = CompanyResult.model_validate(response["company_result"])
            result = _validate_worker_result(task, result)
        except Exception:
            logger.exception("Company worker failed")
            result = insufficient_result(task, [], error_code="WORKER_FAILED")
            messages = []
        return {
            "worker_messages": messages,
            "company_result": result.model_dump(mode="json"),
            "run_status": "retrieved",
        }

    def presentation_finalizer(
        state: VerificationWorkflowState, config: RunnableConfig
    ) -> dict:
        report = CompanyResult.model_validate(state["company_result"])
        view = make_report_view(
            model, report, _as_plan(state), app.companies, config=config
        )
        return {
            "final_report": report.model_dump(mode="json"),
            "report_view": view.model_dump(mode="json"),
            "run_status": "completed",
        }

    builder = StateGraph(
        VerificationWorkflowState,
        input_schema=VerificationInput,
    )
    builder.add_node("query_router", query_router)
    builder.add_node("review_plan", review_plan)
    builder.add_node("company_worker", company_worker)
    builder.add_node("presentation_finalizer", presentation_finalizer)

    builder.add_edge(START, "query_router")
    builder.add_conditional_edges(
        "query_router", route_action, {"review_plan": "review_plan", END: END}
    )
    builder.add_conditional_edges(
        "review_plan",
        route_decision,
        {
            "query_router": "query_router",
            "company_worker": "company_worker",
            END: END,
        },
    )
    builder.add_edge("company_worker", "presentation_finalizer")
    builder.add_edge("presentation_finalizer", END)
    return builder.compile(
        checkpointer=checkpointer, name="verification_workflow"
    )
