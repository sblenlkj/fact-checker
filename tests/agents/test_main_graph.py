"""Offline orchestration tests: Planner, HITL, parallel fan-out, aggregation, UI."""

import threading
from uuid import uuid4

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from fact_checker.agents.main_graph.aggregator import aggregate_results
from fact_checker.agents.planner.contracts import VerificationPlan
from fact_checker.agents.presentation_finalizer.agent import validate_report_view
from fact_checker.agents.presentation_finalizer.contracts import (
    ClaimCard, CompanySection, ReportView,
)
from fact_checker.agents.simple_fact_checker.graph.contracts import (
    Claim, ClaimVerdict, CompanyResult, CompanyTask, EvidenceBlock,
)
from fact_checker.agents.main_graph.legacy_workflow import create_main_graph
from fact_checker.capabilities.bootstrap import create_app


COMPANY_IDS = ("lepestok", "furniture", "restaurant")


def plan_for(n: int) -> VerificationPlan:
    return VerificationPlan(tasks=[
        CompanyTask(company_id=company_id, claims=[
            Claim(
                claim_id=f"c{i + 1}",
                company_id=company_id,
                text=f"Проверить компанию {company_id}",
            )
        ])
        for i, company_id in enumerate(COMPANY_IDS[:n])
    ])


class PlannerFinalizerStub(BaseChatModel):
    """Simulate model tool calls rather than bypassing the real agent loop."""

    plan: VerificationPlan
    invalid_presentation: bool = False
    think_before_submit: bool = False
    feedback_seen: list[str] = []
    tool_names: list[str] = []

    @property
    def _llm_type(self):
        return "planner-finalizer-test"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        self.tool_names = [tool.name for tool in tools]
        return self

    def with_structured_output(self, schema, **kwargs):
        assert schema is ReportView
        def respond(messages):
            sections = []
            for company in self.plan.tasks:
                sections.append(CompanySection(
                    company_id=company.company_id,
                    heading=company.company_id,
                    cards=[
                        ClaimCard(
                            claim_id=claim.claim_id,
                            heading=claim.text,
                            short_explanation="Готово",
                        )
                        for claim in company.claims
                    ],
                ))
            if self.invalid_presentation:
                sections[0].cards[0].claim_id = "unknown"
            view = ReportView(title="Результат", sections=sections)
            return view
        return RunnableLambda(respond)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if "VerificationPlan" in self.tool_names:
            if self.think_before_submit and not any(
                isinstance(item, ToolMessage) for item in messages
            ):
                self.feedback_seen.append(messages[-1].content)
                msg = AIMessage(content="", tool_calls=[{
                    "id": "think_plan", "name": "think",
                    "args": {"note": "Проверить группировку по компаниям"},
                }])
            else:
                if not self.think_before_submit:
                    self.feedback_seen.append(messages[-1].content)
                msg = AIMessage(content="", tool_calls=[{
                    "id": "submit_plan",
                    "name": "VerificationPlan",
                    "args": self.plan.model_dump(mode="json"),
                }])

        else:
            raise AssertionError("Unexpected tool set in agent")
        return ChatResult(generations=[ChatGeneration(message=msg)])


class FakeWorker:
    def __init__(self, fail_company=None):
        self.calls = []
        self.fail_company = fail_company
        self.lock = threading.Lock()

    def invoke(self, payload, *, context=None, config=None):
        task = CompanyTask.model_validate(payload["task"])
        assert context.company_id == task.company_id
        with self.lock:
            self.calls.append(task.company_id)
        if task.company_id == self.fail_company:
            raise RuntimeError("Synthetic worker outage")
        evidence = EvidenceBlock(
            evidence_id=f"ev_{task.company_id}",
            source="get_company_info",
            title=task.company_id,
            data={"content": "Вымышленные данные"},
        )
        return {"company_result": CompanyResult(
            company_id=task.company_id,
            evidence=[evidence],
            claims=[
                ClaimVerdict(
                    claim_id=claim.claim_id,
                    verdict="SUPPORTED",
                    explanation="Синтетический вердикт из тестового worker",
                    evidence_ids=[evidence.evidence_id],
                )
                for claim in task.claims
            ],
        )}


def start(graph, name="проверить компании"):
    config = {"configurable": {"thread_id": str(uuid4())}}
    pending = graph.invoke({"original_text": name}, config=config)
    assert "__interrupt__" in pending
    action_id = pending["__interrupt__"][0].value["action_id"]
    return config, pending, action_id


@pytest.mark.parametrize("company_count", [1, 2, 3])
def test_full_workflow_fanout_and_human_approval(company_count):
    model = PlannerFinalizerStub(plan=plan_for(company_count))
    worker = FakeWorker()
    graph = create_main_graph(
        model, create_app(), worker_graph=worker, checkpointer=MemorySaver()
    )
    config, pending, action_id = start(graph)
    assert worker.calls == []
    assert len(pending["__interrupt__"][0].value["plan"]["tasks"]) == company_count

    result = graph.invoke(
        Command(resume={"action_id": action_id, "decision": "approve"}),
        config=config,
    )
    assert result["run_status"] == "completed"
    assert set(worker.calls) == set(COMPANY_IDS[:company_count])
    report = result["final_report"]
    assert len(report.results) == company_count
    assert len(report.evidence_registry) == company_count
    assert len(result["report_view"].sections) == company_count
    for section, domain in zip(result["report_view"].sections, report.results):
        assert section.company_id == domain.company_id
        assert section.cards[0].claim_id == domain.claims[0].claim_id


def test_reject_never_dispatches_company_workers():
    worker = FakeWorker()
    graph = create_main_graph(
        PlannerFinalizerStub(plan=plan_for(1)),
        create_app(), worker_graph=worker, checkpointer=MemorySaver(),
    )
    config, _, action_id = start(graph)
    result = graph.invoke(Command(resume={
        "action_id": action_id, "decision": "reject"
    }), config=config)
    assert result["run_status"] == "rejected"
    assert not worker.calls


def test_comment_replans_before_new_approval():
    model = PlannerFinalizerStub(plan=plan_for(1))
    worker = FakeWorker()
    graph = create_main_graph(
        model, create_app(), worker_graph=worker, checkpointer=MemorySaver()
    )
    config, _, action_id = start(graph)
    next_pending = graph.invoke(
        Command(resume={
            "action_id": action_id, "decision": "comment",
            "comment": "Проверь отдельно дату основания",
        }),
        config=config,
    )
    assert "__interrupt__" in next_pending
    assert len(model.feedback_seen) == 2
    assert "дату основания" in model.feedback_seen[1]
    assert worker.calls == []


def test_failed_worker_downgrades_only_its_company():
    model = PlannerFinalizerStub(plan=plan_for(2))
    graph = create_main_graph(
        model, create_app(), worker_graph=FakeWorker(fail_company="furniture"),
        checkpointer=MemorySaver(),
    )
    config, _, action_id = start(graph)
    finished = graph.invoke(
        Command(resume={"action_id": action_id, "decision": "approve"}),
        config=config,
    )
    by_company = {
        item.company_id: item for item in finished["final_report"].results
    }
    assert by_company["lepestok"].claims[0].verdict == "SUPPORTED"
    assert by_company["furniture"].claims[0].verdict == "INSUFFICIENT_EVIDENCE"
    assert by_company["furniture"].claims[0].error_code == "WORKER_FAILED"


def test_bad_presentation_uses_deterministic_fallback():
    model = PlannerFinalizerStub(
        plan=plan_for(1), invalid_presentation=True
    )
    graph = create_main_graph(
        model, create_app(), worker_graph=FakeWorker(),
        checkpointer=MemorySaver(),
    )
    config, _, action_id = start(graph)
    finished = graph.invoke(
        Command(resume={"action_id": action_id, "decision": "approve"}),
        config=config,
    )
    assert finished["report_view"].sections[0].cards[0].claim_id == "c1"
    assert finished["report_view"].title == "Результаты проверки утверждений"


def test_aggregator_rejects_cross_company_evidence_and_duplicate_results():
    plan = plan_for(2)
    evidence = EvidenceBlock(
        evidence_id="e1", source="tool", title="Source", data={"content": "Data"}
    )
    invalid = CompanyResult(
        company_id="lepestok", evidence=[evidence],
        claims=[ClaimVerdict(
            claim_id="c1", verdict="SUPPORTED", explanation="Error",
            evidence_ids=["other_company_evidence"],
        )],
    )
    with pytest.raises(ValueError, match="another branch"):
        aggregate_results(plan, [invalid])
    valid = invalid.model_copy(update={"claims": [
        ClaimVerdict(
            claim_id="c1", verdict="SUPPORTED", explanation="OK",
            evidence_ids=["e1"],
        )
    ]})
    with pytest.raises(ValueError, match="duplicate company"):
        aggregate_results(plan, [valid, valid])


def test_plan_disallows_duplicate_company_and_claim_ids():
    with pytest.raises(ValueError, match="exactly one task"):
        VerificationPlan(tasks=[plan_for(1).tasks[0], plan_for(1).tasks[0]])
    task_a = plan_for(1).tasks[0]
    task_b = CompanyTask(company_id="furniture", claims=[
        Claim(claim_id="c1", company_id="furniture", text="Second claim")
    ])
    with pytest.raises(ValueError, match="globally unique"):
        VerificationPlan(tasks=[task_a, task_b])

def test_completed_thread_can_start_new_request_without_old_branch_results():
    model = PlannerFinalizerStub(plan=plan_for(1))
    worker = FakeWorker()
    graph = create_main_graph(
        model, create_app(), worker_graph=worker, checkpointer=MemorySaver()
    )
    config, _, action_id = start(graph)
    first = graph.invoke(
        Command(resume={"action_id": action_id, "decision": "approve"}),
        config=config,
    )
    assert len(first["branch_results"]) == 1
    again = graph.invoke({"original_text": "Второй независимый запрос"}, config=config)
    assert "__interrupt__" in again
    second_id = again["__interrupt__"][0].value["action_id"]
    assert second_id != action_id
    second = graph.invoke(
        Command(resume={"action_id": second_id, "decision": "approve"}),
        config=config,
    )
    assert len(second["branch_results"]) == 1
    assert second["review_count"] == 1
    assert len(worker.calls) == 2


def test_each_approval_action_has_unique_id_and_plan_hash():
    model = PlannerFinalizerStub(plan=plan_for(1))
    worker = FakeWorker()
    graph = create_main_graph(
        model, create_app(), worker_graph=worker, checkpointer=MemorySaver()
    )
    config, pending, action_id = start(graph)
    payload = pending["__interrupt__"][0].value
    assert payload["plan_hash"]
    assert payload["action_id"] == action_id
    assert payload["kind"] == "plan_approval"

def test_planner_can_think_then_return_structured_plan():
    from fact_checker.agents.planner.agent import make_verification_plan

    model = PlannerFinalizerStub(plan=plan_for(2), think_before_submit=True)
    actual = make_verification_plan(
        model, create_app().companies, user_text="Проверь две компании"
    )
    assert len(actual.tasks) == 2
    assert len(model.feedback_seen) == 1


def test_presentation_agent_returns_structured_report_view():
    from fact_checker.agents.presentation_finalizer.agent import make_report_view
    from fact_checker.agents.main_graph.aggregator import AggregatedReport

    plan = plan_for(1)
    report = aggregate_results(plan, [
        FakeWorker().invoke(
            {"task": plan.tasks[0].model_dump(mode="json")},
            context=type("Context", (), {"company_id": "lepestok"})(),
        )["company_result"]
    ])
    view = make_report_view(
        PlannerFinalizerStub(plan=plan),
        report, plan, create_app().companies,
    )
    assert view.title == "Результат"
    assert view.sections[0].cards[0].claim_id == "c1"
