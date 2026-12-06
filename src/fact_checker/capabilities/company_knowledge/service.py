"""Read company facts from a company-indexed dataset."""

from collections.abc import Mapping

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID
from fact_checker.capabilities.prompt_injection_checker import prompt_injection_guard

from .exceptions import UnknownCompany, UnknownCompanyTopic
from .models import CompanyInfo, CompanyTopic


class CompanyKnowledgeService:
    """Return a bounded fact fragment for a selected company and topic."""

    def __init__(
        self, companies: Mapping[CompanyId, Mapping[CompanyTopic, str]]
    ) -> None:
        self._companies = companies

    @prompt_injection_guard
    def get_info(
        self, topic: CompanyTopic, *, company_id: CompanyId = DEFAULT_COMPANY_ID
    ) -> CompanyInfo:
        company = self._companies.get(company_id)
        if company is None:
            raise UnknownCompany(f"Неизвестная компания: {company_id!r}")
        if topic not in company:
            raise UnknownCompanyTopic(f"Неизвестная тема сведений: {topic!r}")
        return CompanyInfo(company_id=company_id, topic=topic, content=company[topic])
