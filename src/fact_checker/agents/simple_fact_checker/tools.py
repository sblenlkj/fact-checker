"""Build simple LLM-facing tools bound to the supplied capability services.

Tool schemas expose only primitive types; domain types stay inside capabilities.
"""

from decimal import Decimal

from langchain.tools import tool
from langchain_core.tools import BaseTool

from fact_checker.capabilities.company_knowledge.models import CompanyTopic
from fact_checker.capabilities.converter.models import Currency
from fact_checker.capabilities.financial_data.models import FinancialMetric, Period
from typing import cast

from fact_checker.capabilities.bootstrap import App


def create_tools(app: App) -> list[BaseTool]:
    """Capture capability services once; no LangChain runtime context required."""

    @tool
    def get_company_info(topic: str) -> str:
        """Get company information by topic: overview, leadership, or products."""
        return app.company_knowledge.get_info(
            cast(CompanyTopic, topic)
        ).model_dump_json()

    @tool
    def get_financial_data(metric: str, start_month: int, end_month: int) -> str:
        """Get revenue or expenses for 2025. Use month numbers 1–12: January=1, February=2, March=3, April=4, May=5, June=6, July=7, August=8, September=9, October=10, November=11, December=12. For one month set start_month=end_month; both ends are inclusive."""
        period = Period(start=start_month, end=end_month)
        return app.financial_data.get_data(
            cast(FinancialMetric, metric), period
        ).model_dump_json()

    @tool
    def convert_currency(amount: float, from_currency: str, to_currency: str) -> str:
        """Convert a monetary amount between two currencies."""
        return app.converter.convert(
            Decimal(str(amount)),
            cast(Currency, from_currency),
            cast(Currency, to_currency),
        ).model_dump_json()

    @tool
    def think(plan: str) -> str:
        """Record a short numbered plan for checking multiple claims before calling data tools."""
        return plan

    return [get_company_info, get_financial_data, convert_currency, think]
