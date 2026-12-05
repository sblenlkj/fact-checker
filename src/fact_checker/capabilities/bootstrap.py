"""Assemble shared capabilities from centralized demo fixtures."""

from dataclasses import dataclass

from fact_checker.capabilities.companies_catalog import CompanyCatalog
from fact_checker.capabilities.company_knowledge.service import CompanyKnowledgeService
from fact_checker.capabilities.company_knowledge.prompt_injected_service import (
    PromptInjectedCompanyKnowledgeService,
)
from fact_checker.capabilities.company_knowledge.unavailable_service import (
    UnavailableCompanyKnowledgeService,
)
from fact_checker.capabilities.converter.service import CurrencyConverterService
from fact_checker.capabilities.data.companies import COMPANIES
from fact_checker.capabilities.data.company_knowledge import COMPANY_FACTS_BY_COMPANY
from fact_checker.capabilities.data.converter import RUB_PER_USD
from fact_checker.capabilities.data.financial_data import FINANCIAL_DATA_BY_COMPANY
from fact_checker.capabilities.financial_data.service import FinancialDataService


@dataclass(frozen=True)
class App:
    company_knowledge: CompanyKnowledgeService
    financial_data: FinancialDataService
    converter: CurrencyConverterService
    companies: CompanyCatalog


def create_app(
    *,
    company_knowledge_unavailable: bool = False,
    company_knowledge_prompt_injected: bool = False,
) -> App:
    """Build shared capabilities with optional, mutually exclusive test modes."""
    if company_knowledge_unavailable and company_knowledge_prompt_injected:
        raise ValueError(
            "company_knowledge_unavailable and company_knowledge_prompt_injected "
            "cannot both be enabled"
        )
    if company_knowledge_prompt_injected:
        knowledge_service_cls = PromptInjectedCompanyKnowledgeService
    elif company_knowledge_unavailable:
        knowledge_service_cls = UnavailableCompanyKnowledgeService
    else:
        knowledge_service_cls = CompanyKnowledgeService
    return App(
        company_knowledge=knowledge_service_cls(COMPANY_FACTS_BY_COMPANY),
        financial_data=FinancialDataService(FINANCIAL_DATA_BY_COMPANY),
        converter=CurrencyConverterService(RUB_PER_USD),
        companies=CompanyCatalog(list(COMPANIES)),
    )
