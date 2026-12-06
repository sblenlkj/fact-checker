"""Tests for capability error handling at the evidence boundary."""

import json

from langchain_core.messages import AIMessage, ToolMessage

from fact_checker.agents.simple_fact_checker.graph.evidence_service import (
    collect_evidence,
)


def test_prompt_injection_error_invalidates_all_retrieved_evidence():
    calls = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "company_info_call",
                "name": "get_company_info",
                "args": {"topic": "leadership"},
            },
            {
                "id": "financial_call",
                "name": "get_financial_data",
                "args": {"metric": "revenue", "start_month": 1, "end_month": 1},
            },
        ],
    )
    rejected = ToolMessage(
        content=json.dumps(
            {
                "error": {
                    "code": "PROMPT_INJECTION_DETECTED",
                    "message": "Данные не прошли проверку безопасности.",
                    "retryable": False,
                }
            },
            ensure_ascii=False,
        ),
        tool_call_id="company_info_call",
    )
    other_valid_data = ToolMessage(
        content=json.dumps(
            {
                "company_id": "lepestok",
                "metric": "revenue",
                "value": "1000",
                "currency": "RUB",
            },
            ensure_ascii=False,
        ),
        tool_call_id="financial_call",
    )

    evidence, error_code = collect_evidence(
        [calls, rejected, other_valid_data], "lepestok"
    )

    assert evidence == []
    assert error_code == "PROMPT_INJECTION_DETECTED"


def test_unrelated_tool_error_does_not_get_misclassified_as_injection():
    calls = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "company_info_call",
                "name": "get_company_info",
                "args": {"topic": "leadership"},
            }
        ],
    )
    unavailable = ToolMessage(
        content=json.dumps(
            {
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "Сервис временно недоступен.",
                    "retryable": True,
                }
            },
            ensure_ascii=False,
        ),
        tool_call_id="company_info_call",
    )

    evidence, error_code = collect_evidence([calls, unavailable], "lepestok")

    assert evidence == []
    assert error_code == "SERVICE_UNAVAILABLE"
