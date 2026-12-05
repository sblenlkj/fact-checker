"""Unit tests for monthly and aggregated financial figures."""

from decimal import Decimal

import pytest

from fact_checker.capabilities.financial_data.exceptions import (
    FinancialPeriodNotFound,
    InvalidFinancialPeriod,
    UnknownFinancialMetric,
)
from fact_checker.capabilities.data.financial_data import FINANCIAL_DATA_BY_COMPANY
from fact_checker.capabilities.financial_data.models import MonthlyData, Period
from fact_checker.capabilities.financial_data.service import FinancialDataService


@pytest.mark.parametrize(
    ("metric", "start", "end", "expected"),
    [
        ("revenue", 1, None, Decimal("1200000")),
        ("revenue", 1, 3, Decimal("4400000")),
        ("revenue", 1, 12, Decimal("18250000")),
        ("expenses", 1, 12, Decimal("12180000")),
    ],
)
def test_financial_totals(
    metric: str, start: int, end: int | None, expected: Decimal
) -> None:
    period = Period(start=start, end=end)
    result = FinancialDataService(FINANCIAL_DATA_BY_COMPANY).get_data(metric, period)  # type: ignore[arg-type]

    assert result.value == expected
    assert result.metric == metric
    assert result.period == period
    assert result.unit == "RUB"


def test_single_month_normalizes_end() -> None:
    assert Period(start=3) == Period(start=3, end=3)


@pytest.mark.parametrize(
    ("start", "end"),
    [(0, 1), (1, 13), (6, 3), (13, None), (True, None), (1, 1.5)],
)
def test_invalid_period(start: int, end: int | None) -> None:
    with pytest.raises(InvalidFinancialPeriod):
        Period(start=start, end=end)


def test_unknown_metric() -> None:
    with pytest.raises(UnknownFinancialMetric):
        FinancialDataService(FINANCIAL_DATA_BY_COMPANY).get_data("profit", Period(start=1))  # type: ignore[arg-type]


def test_missing_month() -> None:
    incomplete_data = {
        "revenue": MonthlyData(
            months={1: Decimal("100"), 3: Decimal("300")}
        )
    }
    service = FinancialDataService({"lepestok": incomplete_data})

    with pytest.raises(FinancialPeriodNotFound):
        service.get_data("revenue", Period(start=1, end=3))
