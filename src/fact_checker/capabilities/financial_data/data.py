"""Synthetic monthly figures in RUB for 2025."""

from decimal import Decimal

from .models import FinancialMetric, MonthlyData


# Synthetic figures in RUB for 2025. One metric -> one month-indexed dataset.
FINANCIAL_DATA: dict[FinancialMetric, MonthlyData] = {
    "revenue": MonthlyData(months={
        1: Decimal(1_200_000),
        2: Decimal(1_350_000),
        3: Decimal(1_850_000),
        4: Decimal(1_420_000),
        5: Decimal(1_650_000),
        6: Decimal(1_400_000),
        7: Decimal(1_300_000),
        8: Decimal(1_390_000),
        9: Decimal(1_480_000),
        10: Decimal(1_510_000),
        11: Decimal(1_600_000),
        12: Decimal(2_100_000),
    }),
    "expenses": MonthlyData(months={
        1: Decimal(850_000),
        2: Decimal(910_000),
        3: Decimal(1_150_000),
        4: Decimal(970_000),
        5: Decimal(1_070_000),
        6: Decimal(960_000),
        7: Decimal(920_000),
        8: Decimal(950_000),
        9: Decimal(980_000),
        10: Decimal(1_010_000),
        11: Decimal(1_080_000),
        12: Decimal(1_330_000),
    }),
}

