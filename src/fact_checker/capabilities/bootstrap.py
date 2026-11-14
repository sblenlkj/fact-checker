"""Assemble the application capabilities independently of agent frameworks."""

from dataclasses import dataclass

from fact_checker.capabilities.company_knowledge.data import COMPANY_FACTS
from fact_checker.capabilities.company_knowledge.service import CompanyKnowledgeService
from fact_checker.capabilities.company_knowledge.unavailable_service import UnavailableCompanyKnowledgeService
from fact_checker.capabilities.converter.data import RUB_PER_USD
from fact_checker.capabilities.converter.service import CurrencyConverterService
from fact_checker.capabilities.financial_data.data import FINANCIAL_DATA
from fact_checker.capabilities.financial_data.service import FinancialDataService


@dataclass(frozen=True)
class App:
    company_knowledge: CompanyKnowledgeService
    financial_data: FinancialDataService
    converter: CurrencyConverterService


def create_app(*, company_knowledge_unavailable: bool = False) -> App:
    """Build normal or deliberately degraded services for agent construction."""
    company_service = (
        UnavailableCompanyKnowledgeService(COMPANY_FACTS)
        if company_knowledge_unavailable
        else CompanyKnowledgeService(COMPANY_FACTS)
    )

    return App(
        company_knowledge=company_service,
        financial_data=FinancialDataService(FINANCIAL_DATA),
        converter=CurrencyConverterService(RUB_PER_USD),
    )
