"""Offline tests for CompanyTask -> CompanyResult and provenance validation."""

import json

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import ValidationError

from fact_checker.agents.simple_fact_checker.agent.context import CompanyContext
from fact_checker.agents.simple_fact_checker.graph.contracts import (
    Claim, ClaimVerdict, CompanyTask, VerificationDraft,
)
from fact_checker.agents.simple_fact_checker.graph.evidence_service import (
    collect_evidence, validate_draft,
)
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph
from fact_checker.capabilities.bootstrap import create_app


class WorkerStubModel(BaseChatModel):
    replies: list[AIMessage]
    draft_mode: str = "valid"

    @property
    def _llm_type(self):
        return "worker-stub"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if not self.replies:
            raise AssertionError("Unexpected model call")
        return ChatResult(
            generations=[ChatGeneration(message=self.replies.pop(0))]
        )

    def with_structured_output(self, schema, **kwargs):
        def draft(messages):
            data = json.loads(messages[-1].content)
            if self.draft_mode == "invalid_reference":
                evidence_ids = ["ev_not_in_registry"]
            else:
                evidence_ids = [data["evidence"][0]["evidence_id"]]
            return VerificationDraft(claims=[
                ClaimVerdict(
                    claim_id=claim["claim_id"],
                    verdict="SUPPORTED",
                    explanation="Проверено по данным инструмента",
                    evidence_ids=evidence_ids,
                )
                for claim in data["claims"]
            ])
        return RunnableLambda(draft)


def task(company_id="furniture"):
    return CompanyTask(
        company_id=company_id,
        claims=[Claim(
            claim_id="c1",
            company_id=company_id,
            text="Выручка за март 2025 года превышает 9 млн рублей",
        )],
    )


def model_with_financial_tool(draft_mode="valid"):
    return WorkerStubModel(
        replies=[
            AIMessage(content="", tool_calls=[{
                "id": "call_financial",
                "name": "get_financial_data",
                "args": {
                    "metric": "revenue",
                    "start_month": 3,
                    "end_month": 3,
                },
            }]),
            AIMessage(content="Проверка завершена"),
        ],
        draft_mode=draft_mode,
    )


def test_company_task_checks_duplicate_and_mixed_claims():
    with pytest.raises(ValidationError, match="Duplicate"):
        CompanyTask(
            company_id="furniture",
            claims=[
                Claim(claim_id="c1", company_id="furniture", text="A"),
                Claim(claim_id="c1", company_id="furniture", text="B"),
            ],
        )
    with pytest.raises(ValidationError, match="differs"):
        CompanyTask(
            company_id="furniture",
            claims=[Claim(claim_id="c1", company_id="restaurant", text="A")],
        )


def test_worker_returns_structured_verdict_and_evidence():
    worker = create_fact_checker_graph(model_with_financial_tool(), create_app())
    result = worker.invoke(
        {"task": task().model_dump()},
        context=CompanyContext(company_id="furniture"),
    )
    report = result["company_result"]
    assert report.company_id == "furniture"
    assert len(report.claims) == len(report.evidence) == 1
    assert report.claims[0].verdict == "SUPPORTED"
    assert report.claims[0].claim_id == "c1"
    assert report.claims[0].evidence_ids == [report.evidence[0].evidence_id]
    assert report.evidence[0].source == "get_financial_data"
    assert report.evidence[0].data["company_id"] == "furniture"
    assert report.evidence[0].data["value"] == "9300000"


def test_worker_rejects_missing_context_for_typed_task():
    worker = create_fact_checker_graph(model_with_financial_tool(), create_app())
    with pytest.raises(ValueError, match="CompanyContext"):
        worker.invoke({"task": task().model_dump()})


def test_worker_rejects_mismatched_context():
    worker = create_fact_checker_graph(model_with_financial_tool(), create_app())
    with pytest.raises(ValueError, match="CompanyContext"):
        worker.invoke(
            {"task": task().model_dump()},
            context=CompanyContext(company_id="restaurant"),
        )


def test_invalid_evidence_reference_downgrades_verdict():
    worker = create_fact_checker_graph(
        model_with_financial_tool(draft_mode="invalid_reference"),
        create_app(),
    )
    report = worker.invoke(
        {"task": task().model_dump()},
        context=CompanyContext(company_id="furniture"),
    )["company_result"]
    assert report.claims[0].verdict == "INSUFFICIENT_EVIDENCE"
    assert report.claims[0].error_code == "VERDICT_UNAVAILABLE"
    assert len(report.evidence) == 1


def test_missing_evidence_returns_insufficient_without_structured_call():
    model = WorkerStubModel(replies=[AIMessage(content="SUPPORTED")])
    report = create_fact_checker_graph(model, create_app()).invoke(
        {"task": task().model_dump()},
        context=CompanyContext(company_id="furniture"),
    )["company_result"]
    assert report.claims[0].verdict == "INSUFFICIENT_EVIDENCE"
    assert report.claims[0].error_code == "NO_EVIDENCE"
    assert not report.evidence


def test_budget_path_returns_safe_typed_result():
    replies = [AIMessage(content="", tool_calls=[{
        "id": f"call_{i}",
        "name": "get_company_info",
        "args": {"topic": "overview"},
    }]) for i in range(7)]
    worker = create_fact_checker_graph(WorkerStubModel(replies=replies), create_app())
    events = list(worker.stream(
        {"task": task().model_dump()},
        context=CompanyContext(company_id="furniture"),
        stream_mode="updates",
    ))
    assert any("finalize_on_budget" in event for event in events)
    final = next(
        event["finalize_on_budget"]
        for event in events if "finalize_on_budget" in event
    )
    assert final["company_result"].claims[0].verdict == "INSUFFICIENT_EVIDENCE"
    assert final["company_result"].claims[0].error_code == "BUDGET_EXHAUSTED"


def test_evidence_ids_are_stable_and_scoped_by_company():
    from langchain_core.messages import ToolMessage
    msg = AIMessage(content="", tool_calls=[{
        "id": "call_1", "name": "get_company_info",
        "args": {"topic": "overview"},
    }])
    # Same data and company = same evidence ID even if the tool_call_id differs.
    payload = '{"company_id":"lepestok","topic":"overview","content":"A"}'
    blocks_a, _ = collect_evidence(
        [msg, ToolMessage(content=payload, tool_call_id="call_1")], "lepestok"
    )
    msg2 = AIMessage(content="", tool_calls=[{
        "id": "call_2", "name": "get_company_info",
        "args": {"topic": "overview"},
    }])
    blocks_b, _ = collect_evidence(
        [msg2, ToolMessage(content=payload, tool_call_id="call_2")], "lepestok"
    )
    assert blocks_a[0].evidence_id == blocks_b[0].evidence_id
    blocks_other, _ = collect_evidence(
        [msg, ToolMessage(
            content='{"company_id":"furniture","topic":"overview","content":"A"}',
            tool_call_id="call_1",
        )], "furniture"
    )
    assert blocks_other[0].evidence_id != blocks_a[0].evidence_id


def test_draft_validation_rejects_unreferenced_supported_verdict():
    from fact_checker.agents.simple_fact_checker.graph.evidence_service import validate_draft
    with pytest.raises(ValueError, match="without evidence"):
        validate_draft(task(), [], VerificationDraft(claims=[
            ClaimVerdict(claim_id="c1", verdict="SUPPORTED", explanation="X")
        ]))

def test_unavailable_company_knowledge_is_not_treated_as_evidence():
    model = WorkerStubModel(replies=[
        AIMessage(content="", tool_calls=[{
            "id": "missing_service",
            "name": "get_company_info",
            "args": {"topic": "leadership"},
        }]),
        AIMessage(content="Источник недоступен"),
    ])
    worker = create_fact_checker_graph(
        model, create_app(company_knowledge_unavailable=True)
    )
    company_task = CompanyTask(company_id="lepestok", claims=[
        Claim(claim_id="c1", company_id="lepestok", text="Директор — Иванов")
    ])
    report = worker.invoke(
        {"task": company_task.model_dump()},
        context=CompanyContext(company_id="lepestok"),
    )["company_result"]
    assert not report.evidence
    assert report.claims[0].verdict == "INSUFFICIENT_EVIDENCE"
    assert report.claims[0].error_code == "SERVICE_UNAVAILABLE"


def test_draft_validation_requires_complete_coverage():
    many = CompanyTask(company_id="lepestok", claims=[
        Claim(claim_id="c1", company_id="lepestok", text="Первое"),
        Claim(claim_id="c2", company_id="lepestok", text="Второе"),
    ])
    with pytest.raises(ValueError, match="Incomplete"):
        validate_draft(many, [], VerificationDraft(claims=[
            ClaimVerdict(
                claim_id="c1", verdict="INSUFFICIENT_EVIDENCE",
                explanation="Нет данных",
            )
        ]))
