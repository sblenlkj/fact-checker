"""Contract tests for the one-company Query Planner."""

import pytest
from pydantic import ValidationError

from fact_checker.agents.planner.contracts import QueryPlan
from fact_checker.agents.simple_fact_checker.graph.contracts import Claim, CompanyTask


def task(company_id: str = "lepestok") -> CompanyTask:
    return CompanyTask(
        company_id=company_id,
        claims=[
            Claim(
                claim_id="claim_1",
                company_id=company_id,
                text="Генеральный директор — Иванов Иван Иванович.",
                verification_question="Кто указан генеральным директором компании?",
            )
        ],
    )


def test_query_plan_accepts_only_lepestok():
    plan = QueryPlan(tasks=[task()])

    assert len(plan.tasks) == 1
    assert plan.tasks[0].company_id == "lepestok"
    assert plan.tasks[0].claims[0].verification_question


def test_query_plan_rejects_another_company():
    with pytest.raises(ValidationError, match="supports only"):
        QueryPlan(tasks=[task("furniture")])


def test_query_plan_rejects_multiple_company_tasks():
    with pytest.raises(ValidationError):
        QueryPlan(tasks=[task(), task("furniture")])
