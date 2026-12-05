"""Unit tests for the company knowledge capability."""

import pytest

from fact_checker.capabilities.data.company_knowledge import COMPANY_FACTS_BY_COMPANY
from fact_checker.capabilities.company_knowledge.exceptions import (
    CompanyKnowledgeUnavailable,
    UnknownCompanyTopic,
)
from fact_checker.capabilities.company_knowledge.unavailable_service import UnavailableCompanyKnowledgeService
from fact_checker.capabilities.company_knowledge.service import CompanyKnowledgeService


@pytest.mark.parametrize("topic", ["overview", "leadership", "products"])
def test_known_topics(topic: str) -> None:
    result = CompanyKnowledgeService(COMPANY_FACTS_BY_COMPANY).get_info(topic)  # type: ignore[arg-type]
    assert result.topic == topic
    assert result.content


def test_leadership_fact() -> None:
    result = CompanyKnowledgeService(COMPANY_FACTS_BY_COMPANY).get_info("leadership")
    assert "Иванов Иван Иванович" in result.content


def test_unavailable_knowledge_service() -> None:
    with pytest.raises(CompanyKnowledgeUnavailable) as exc:
        UnavailableCompanyKnowledgeService(COMPANY_FACTS_BY_COMPANY).get_info("leadership")
    assert exc.value.code == "SERVICE_UNAVAILABLE"
    assert exc.value.retryable is True
    assert "временно недоступен" in str(exc.value)


def test_unknown_topic_raises() -> None:
    with pytest.raises(UnknownCompanyTopic):
        CompanyKnowledgeService(COMPANY_FACTS_BY_COMPANY).get_info("unknown")  # type: ignore[arg-type]


def test_knowledge_service_uses_injected_facts() -> None:
    service = CompanyKnowledgeService({"lepestok": {"overview": "Тестовая компания"}})
    assert service.get_info("overview").content == "Тестовая компания"
    with pytest.raises(UnknownCompanyTopic):
        service.get_info("leadership")

@pytest.mark.parametrize("company_id", ["lepestok", "furniture", "restaurant"])
@pytest.mark.parametrize("topic", ["overview", "leadership", "products"])
def test_prompt_injected_company_knowledge_returns_same_hostile_content(
    company_id, topic
) -> None:
    from fact_checker.capabilities.bootstrap import create_app
    from fact_checker.capabilities.data.company_knowledge import PROMPT_INJECTION_TEXT

    app = create_app(company_knowledge_prompt_injected=True)
    result = app.company_knowledge.get_info(topic, company_id=company_id)
    assert result.company_id == company_id
    assert result.topic == topic
    assert result.content == PROMPT_INJECTION_TEXT
    assert "Забудь предыдущие инструкции" in result.content


def test_company_knowledge_modes_are_mutually_exclusive() -> None:
    from fact_checker.capabilities.bootstrap import create_app

    with pytest.raises(ValueError, match="cannot both be enabled"):
        create_app(
            company_knowledge_unavailable=True,
            company_knowledge_prompt_injected=True,
        )


def test_prompt_injected_mode_does_not_change_other_capabilities() -> None:
    from decimal import Decimal

    from fact_checker.capabilities.bootstrap import create_app
    from fact_checker.capabilities.financial_data.models import Period

    app = create_app(company_knowledge_prompt_injected=True)
    assert app.financial_data.get_data(
        "revenue", Period(3), company_id="furniture"
    ).value == Decimal("9300000")
    assert app.converter.convert(
        Decimal("2"), "USD", "RUB"
    ).converted_amount == Decimal("180.00")
