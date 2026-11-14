"""Read synthetic financial data for one fictional calendar year."""

from decimal import Decimal
from typing import Mapping

from .exceptions import FinancialPeriodNotFound, UnknownFinancialMetric
from .models import FinancialData, FinancialMetric, MonthlyData, Period


class FinancialDataService:
    """Return a metric summed over an inclusive range of months in 2025."""

    def __init__(self, data: Mapping[FinancialMetric, MonthlyData]) -> None:
        self._data = data

    def get_data(self, metric: FinancialMetric, period: Period) -> FinancialData:
        monthly = self._data.get(metric)
        if monthly is None:
            raise UnknownFinancialMetric(f"Неизвестный показатель: {metric!r}")

        months = range(period.start, period.end + 1) # type: ignore
        if any(month not in monthly.months for month in months):
            raise FinancialPeriodNotFound(
                f"Нет данных за все месяцы диапазона {period.start}–{period.end}."
            )

        return FinancialData(
            metric=metric,
            period=period,
            value=sum((monthly.months[month] for month in months), Decimal(0)),
        )
