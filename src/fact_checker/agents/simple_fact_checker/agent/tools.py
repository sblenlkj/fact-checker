"""LLM-facing tools resolve company scope from LangGraph runtime context.

Services are shared across invocations. The LLM cannot specify a company ID.
"""

from decimal import Decimal
from typing import Annotated

from langchain.tools import tool
from langchain_core.tools import BaseTool
from pydantic import Field
from langgraph.runtime import get_runtime

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID
from .context import CompanyContext

from fact_checker.capabilities.bootstrap import App
from fact_checker.capabilities.company_knowledge.models import CompanyTopic
from fact_checker.capabilities.converter.models import Currency
from fact_checker.capabilities.financial_data.models import FinancialMetric, Period


def _company_id_from_runtime() -> CompanyId:
    """Read the current invocation scope, retaining the HW1 direct-call default.

    get_runtime() uses the LangGraph execution context and is not an LLM tool
    argument. The fallback exists only for direct legacy calls without a graph.
    """
    try:
        context = get_runtime(CompanyContext).context
    except RuntimeError:
        return DEFAULT_COMPANY_ID
    if context is None:
        return DEFAULT_COMPANY_ID
    if isinstance(context, dict):
        return context.get("company_id", DEFAULT_COMPANY_ID)
    return context.company_id


def create_tools(app: App) -> list[BaseTool]:
    """Bind shared services; resolve the company separately on each tool call."""

    @tool
    def get_company_info(
        topic: Annotated[
            CompanyTopic,
            Field(description=(
                "Which company facts to retrieve: overview = company name, "
                "founding year, location, staff and company sites; "
                "leadership = director; products = products and services."
            )),
        ],
    ) -> str:
        """Retrieve verified facts about the company.

        Use this tool to check company identity, founding date, location,
        employees, facilities, leadership, products or services. Never infer
        company-specific facts from the system prompt.
        """
        return app.company_knowledge.get_info(
            topic, company_id=_company_id_from_runtime()
        ).model_dump_json()

    @tool
    def get_financial_data(
        metric: Annotated[
            FinancialMetric,
            Field(description="Financial metric: revenue = sales, expenses = costs."),
        ],
        start_month: Annotated[
            int,
            Field(ge=1, le=12, description=(
                "First month (inclusive) in 2025. Use integer 1=January, "
                "2=February, 3=March, ..., 12=December."
            )),
        ],
        end_month: Annotated[
            int,
            Field(ge=1, le=12, description=(
                "Last month (inclusive) in 2025, >= start_month. "
                "For a single month set end_month=start_month; "
                "for the full year use start_month=1, end_month=12."
            )),
        ],
    ) -> str:
        """Retrieve actual revenue or expenses for a period in 2025, in RUB.

        Use this tool for monthly, quarterly or annual financial claims.
        The only available year is 2025; months are integers, not strings.
        The result sums all months in the inclusive range. For example,
        March is start_month=3 and end_month=3; January–March is 1 to 3.
        """
        period = Period(start=start_month, end=end_month)
        return app.financial_data.get_data(
            metric, period, company_id=_company_id_from_runtime()
        ).model_dump_json()

    @tool
    def convert_currency(
        amount: Annotated[
            float,
            Field(ge=0, allow_inf_nan=False, description=(
                "Finite non-negative amount to convert, for example 4400000.0. "
                "Zero is valid. Do not include currency symbols."
            )),
        ],
        from_currency: Annotated[
            Currency,
            Field(description="Source currency: RUB or USD."),
        ],
        to_currency: Annotated[
            Currency,
            Field(description="Target currency: RUB or USD; must differ from source."),
        ],
    ) -> str:
        """Convert a monetary amount between RUB and USD.

        Use when a claim compares amounts in different currencies, after
        obtaining any needed actual financial figures. The rate is supplied
        by the capability, not chosen by the model. Only RUB/USD and USD/RUB
        are supported; same-currency conversions are not supported.
        """
        return app.converter.convert(
            Decimal(str(amount)), from_currency, to_currency
        ).model_dump_json()

    return [get_company_info, get_financial_data, convert_currency]
