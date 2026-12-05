"""Typed period, monthly figures and response for synthetic financial data."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Mapping

from pydantic import BaseModel

from .exceptions import InvalidFinancialPeriod
from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID

FinancialMetric = Literal["revenue", "expenses"]


@dataclass(frozen=True)
class Period:
    """Inclusive month range within the dataset's single calendar year.

    Period(start=3) requests March; Period(start=3, end=5) requests March–May.
    Use Period(1, 12) for the full year.
    """

    start: int
    end: int | None = None

    def __post_init__(self) -> None:
        end = self.start if self.end is None else self.end
        if type(self.start) is not int or type(end) is not int:
            raise InvalidFinancialPeriod("Месяцы должны быть целыми числами.")
        if not 1 <= self.start <= end <= 12:
            raise InvalidFinancialPeriod(
                "Ожидается диапазон месяцев 1 <= start <= end <= 12."
            )
        object.__setattr__(self, "end", end)


@dataclass(frozen=True)
class MonthlyData:
    """Figures by month; the metric is selected by the outer dictionary."""

    months: Mapping[int, Decimal]


class FinancialData(BaseModel):
    company_id: CompanyId = DEFAULT_COMPANY_ID
    metric: FinancialMetric
    period: Period
    value: Decimal
    unit: Literal["RUB"] = "RUB"
