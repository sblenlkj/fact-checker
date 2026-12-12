"""Contract tests for the one-company Query Planner."""

import pytest
from pydantic import ValidationError

from fact_checker.agents.planner.contracts import (
    QueryPlan,
    RouterResult,
)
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



def test_router_accepts_verification_action():
    plan = QueryPlan(tasks=[task()])
    result = RouterResult.model_validate({
        "type": "verification", "plan": plan.model_dump(),
    })

    assert result.type == "verification"
    assert result.plan == plan


def test_router_accepts_direct_response():
    result = RouterResult.model_validate({
        "type": "direct_response", "message": "  Запрос вне темы.  ",
    })

    assert result.type == "direct_response"
    assert result.message == "Запрос вне темы."


@pytest.mark.parametrize("action", [
    {"type": "verification"},
    {"type": "verification", "plan": {"tasks": []}},
    {"type": "verification", "plan": QueryPlan(tasks=[task()]).model_dump(),
     "message": "Unexpected message"},
    {"type": "direct_response"},
    {"type": "direct_response", "message": "   "},
    {"type": "direct_response", "message": "Запрос вне темы.",
     "plan": QueryPlan(tasks=[task()]).model_dump()},
    {"type": "approve", "message": "Bypass approval"},
])
def test_router_rejects_invalid_or_mixed_actions(action):
    with pytest.raises(ValidationError):
        RouterResult.model_validate(action)


def test_router_schema_has_flat_fields():
    schema = RouterResult.model_json_schema()
    assert set(schema["properties"]) == {"type", "plan", "message"}
    assert "discriminator" not in str(schema)


def test_router_rejects_empty_result():
    with pytest.raises(ValidationError):
        RouterResult.model_validate({})
