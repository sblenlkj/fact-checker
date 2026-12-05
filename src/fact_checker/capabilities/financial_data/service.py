"""Read synthetic monthly financial figures for a selected company."""

from collections.abc import Mapping
from decimal import Decimal

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID
from .exceptions import (
    FinancialPeriodNotFound,
    UnknownFinancialMetric,
    UnknownFinancialCompany,
)
from .models import FinancialData, FinancialMetric, MonthlyData, Period


class FinancialDataService:
    """Sum a 2025 metric across an inclusive range of months."""

    def __init__(
        self, companies: Mapping[CompanyId, Mapping[FinancialMetric, MonthlyData]]
    ) -> None:
        self._companies = companies

    def get_data(
        self,
        metric: FinancialMetric,
        period: Period,
        *,
        company_id: CompanyId = DEFAULT_COMPANY_ID,
    ) -> FinancialData:
        company = self._companies.get(company_id)
        if company is None:
            raise UnknownFinancialCompany(f"Неизвестная компания: {company_id!r}")
        monthly = company.get(metric)
        if monthly is None:
            raise UnknownFinancialMetric(f"Неизвестный показатель: {metric!r}")

        months = range(period.start, period.end + 1)
        if any(month not in monthly.months for month in months):
            raise FinancialPeriodNotFound(
                f"Нет данных за все месяцы диапазона {period.start}–{period.end}."
            )

        return FinancialData(
            company_id=company_id,
            metric=metric,
            period=period,
            value=sum((monthly.months[month] for month in months), Decimal(0)),
        )
