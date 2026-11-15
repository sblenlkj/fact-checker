"""Unit tests for the company knowledge capability."""

import pytest

from fact_checker.capabilities.company_knowledge.data import COMPANY_FACTS
from fact_checker.capabilities.company_knowledge.exceptions import (
    CompanyKnowledgeUnavailable,
    UnknownCompanyTopic,
)
from fact_checker.capabilities.company_knowledge.unavailable_service import UnavailableCompanyKnowledgeService
from fact_checker.capabilities.company_knowledge.service import CompanyKnowledgeService


@pytest.mark.parametrize("topic", ["overview", "leadership", "products"])
def test_known_topics(topic: str) -> None:
    result = CompanyKnowledgeService(COMPANY_FACTS).get_info(topic)  # type: ignore[arg-type]
    assert result.topic == topic
    assert result.content


def test_leadership_fact() -> None:
    result = CompanyKnowledgeService(COMPANY_FACTS).get_info("leadership")
    assert "Иванов Иван Иванович" in result.content


def test_unavailable_knowledge_service() -> None:
    with pytest.raises(CompanyKnowledgeUnavailable) as exc:
        UnavailableCompanyKnowledgeService(COMPANY_FACTS).get_info("leadership")
    assert exc.value.code == "SERVICE_UNAVAILABLE"
    assert exc.value.retryable is True
    assert "временно недоступен" in str(exc.value)


def test_unknown_topic_raises() -> None:
    with pytest.raises(UnknownCompanyTopic):
        CompanyKnowledgeService(COMPANY_FACTS).get_info("unknown")  # type: ignore[arg-type]


def test_knowledge_service_uses_injected_facts() -> None:
    service = CompanyKnowledgeService({"overview": "Тестовая компания"})
    assert service.get_info("overview").content == "Тестовая компания"
    with pytest.raises(UnknownCompanyTopic):
        service.get_info("leadership")
