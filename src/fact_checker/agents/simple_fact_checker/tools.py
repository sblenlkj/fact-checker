"""LLM-facing tools: validated argument schemas and service closures.

Descriptions here are the model's source of truth for tool selection and usage.
"""

from decimal import Decimal
from typing import Annotated

from langchain.tools import tool
from langchain_core.tools import BaseTool
from pydantic import Field

from fact_checker.capabilities.bootstrap import App
from fact_checker.capabilities.company_knowledge.models import CompanyTopic
from fact_checker.capabilities.converter.models import Currency
from fact_checker.capabilities.financial_data.models import FinancialMetric, Period


def create_tools(app: App) -> list[BaseTool]:
    """Bind capabilities at construction time; no model-supplied service context."""

    @tool
    def get_company_info(
        topic: Annotated[
            CompanyTopic,
            Field(description=(
                "Which company facts to retrieve: overview = company name, "
                "founding year, location, employee and shop counts; "
                "leadership = director; products = products and delivery/services."
            )),
        ],
    ) -> str:
        """Retrieve verified facts about the company.

        Use this tool to check company identity, founding date, location,
        employees, shops, leadership, assortment or delivery. Never infer
        company-specific facts from the system prompt.
        """
        return app.company_knowledge.get_info(topic).model_dump_json()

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
        return app.financial_data.get_data(metric, period).model_dump_json()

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

    @tool
    def think(
        plan: Annotated[
            str, Field(description="Short numbered verification plan.")
        ],
    ) -> str:
        """Record a short verification plan for multi-claim questions.

        Optional: call before checking several independent claims; then
        use the data tools to gather evidence. This tool does not verify facts.
        """
        return plan

    return [get_company_info, get_financial_data, convert_currency, think]
