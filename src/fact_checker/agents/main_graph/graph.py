"""Main HW2 graph: Planner → HITL → dynamic Company Workers → aggregation → UI.

This graph contains orchestration, not HTTP auth/permissions or persistence.
For local HITL tests supply a checkpointer and thread_id; Agent Server manages
the checkpointer for deployed graphs.
"""

import hashlib
import json
import operator
from uuid import uuid4
from typing import Annotated, Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite, Send, interrupt
from pydantic import BaseModel
from typing_extensions import NotRequired, TypedDict

from fact_checker.agents.main_graph.aggregator import AggregatedReport, aggregate_results
from fact_checker.agents.planner.agent import make_verification_plan
from fact_checker.agents.planner.contracts import VerificationPlan
from fact_checker.agents.presentation_finalizer.agent import make_report_view
from fact_checker.agents.presentation_finalizer.contracts import ReportView
from fact_checker.agents.simple_fact_checker.agent.context import CompanyContext
from fact_checker.agents.simple_fact_checker.graph.contracts import CompanyResult, CompanyTask
from fact_checker.agents.simple_fact_checker.graph.evidence_service import insufficient_result
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph
from fact_checker.capabilities.bootstrap import App
from fact_checker.core.logger import get_logger

logger = get_logger(__name__)


class ApprovalDecision(BaseModel):
    action_id: str
    decision: Literal["approve", "reject", "comment"]
    comment: str | None = None


class MainGraphState(TypedDict):
    original_text: str
    plan: NotRequired[VerificationPlan]
    feedback: NotRequired[str | None]
    review_count: NotRequired[int]
    action_id: NotRequired[str]
    plan_hash: NotRequired[str]
    decision: NotRequired[str]
    branch_results: Annotated[list[CompanyResult], operator.add]
    final_report: NotRequired[AggregatedReport | None]
    report_view: NotRequired[ReportView | None]
    run_status: NotRequired[str]


class WorkerDispatch(TypedDict):
    task: dict[str, Any]


def _plan_hash(plan: VerificationPlan) -> str:
    blob = json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _as_plan(state: MainGraphState) -> VerificationPlan:
    return VerificationPlan.model_validate(state["plan"])


def create_main_graph(
    model: BaseChatModel,
    app: App,
    *,
    worker_graph=None,
    checkpointer=None,
):
    """Build one graph, reusing the exact same worker for every company."""
    worker = worker_graph if worker_graph is not None else create_fact_checker_graph(
        model, app
    )

    def planner(state: MainGraphState, config: RunnableConfig) -> dict:
        # Completed/rejected thread may receive another user request.
        fresh_request = state.get("run_status") in {"completed", "rejected"}
        feedback = None if fresh_request else state.get("feedback")
        plan = make_verification_plan(
            model, app.companies,
            user_text=state["original_text"],
            feedback=feedback,
            config=config,
        )
        return {
            "plan": plan,
            "action_id": "action_" + uuid4().hex,
            "plan_hash": _plan_hash(plan),
            # Clear previous round results when reusing a persistent thread.
            "branch_results": Overwrite(value=[]),
            "final_report": None,
            "report_view": None,
            "run_status": "awaiting_confirmation",
            "review_count": 1 if fresh_request else state.get("review_count", 0) + 1,
            "feedback": None,
        }

    def review_plan(state: MainGraphState) -> dict:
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
        state: MainGraphState,
    ) -> Literal["planner", "dispatch", "__end__"]:
        if state["decision"] == "comment":
            return "planner"
        if state["decision"] == "reject":
            return END
        return "dispatch"

    def dispatch(state: MainGraphState) -> dict:
        """Barrier before parallel worker fan-out; no shared messages."""
        return {"run_status": "running"}

    def send_company_tasks(state: MainGraphState) -> list[Send]:
        return [
            Send("company_worker", {"task": task.model_dump(mode="json")})
            for task in _as_plan(state).tasks
        ]

    def company_worker(state: WorkerDispatch, config: RunnableConfig) -> dict:
        task = CompanyTask.model_validate(state["task"])
        try:
            response = worker.invoke(
                {"task": task.model_dump(mode="json")},
                context=CompanyContext(company_id=task.company_id),
                config=config,
            )
            result = CompanyResult.model_validate(response["company_result"])
        except Exception:
            logger.exception("Company worker failed: %s", task.company_id)
            result = insufficient_result(task, [], error_code="WORKER_FAILED")
        return {"branch_results": [result]}

    def aggregator(state: MainGraphState) -> dict:
        report = aggregate_results(
            _as_plan(state), state.get("branch_results", [])
        )
        return {"final_report": report, "run_status": "aggregated"}

    def presentation_finalizer(
        state: MainGraphState, config: RunnableConfig
    ) -> dict:
        report = AggregatedReport.model_validate(state["final_report"])
        view = make_report_view(
            model, report, _as_plan(state), app.companies, config=config
        )
        return {"report_view": view, "run_status": "completed"}

    builder = StateGraph(MainGraphState)
    builder.add_node("planner", planner)
    builder.add_node("review_plan", review_plan)
    builder.add_node("dispatch", dispatch)
    builder.add_node("company_worker", company_worker)
    builder.add_node("aggregator", aggregator)
    builder.add_node("presentation_finalizer", presentation_finalizer)

    builder.add_edge(START, "planner")
    builder.add_edge("planner", "review_plan")
    builder.add_conditional_edges(
        "review_plan", route_decision,
        {"planner": "planner", "dispatch": "dispatch", END: END},
    )
    builder.add_conditional_edges("dispatch", send_company_tasks)
    builder.add_edge("company_worker", "aggregator")
    builder.add_edge("aggregator", "presentation_finalizer")
    builder.add_edge("presentation_finalizer", END)
    return builder.compile(
        checkpointer=checkpointer, name="main_graph"
    )
