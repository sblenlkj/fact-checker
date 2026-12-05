"""Single 2025 monthly RUB fixture, keyed first by company ID."""

from decimal import Decimal

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID
from fact_checker.capabilities.financial_data.models import FinancialMetric, MonthlyData

FINANCIAL_DATA_BY_COMPANY: dict[
    CompanyId, dict[FinancialMetric, MonthlyData]
] = {
    DEFAULT_COMPANY_ID: {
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
    },
    "furniture": {
        "revenue": MonthlyData(months={
            month: Decimal(value) for month, value in enumerate((
                8_200_000, 8_750_000, 9_300_000, 9_100_000,
                9_850_000, 10_200_000, 9_600_000, 10_450_000,
                11_100_000, 11_500_000, 12_000_000, 13_300_000,
            ), start=1)
        }),
        "expenses": MonthlyData(months={
            month: Decimal(value) for month, value in enumerate((
                6_750_000, 7_000_000, 7_500_000, 7_380_000,
                7_900_000, 8_150_000, 7_750_000, 8_310_000,
                8_760_000, 9_020_000, 9_550_000, 10_600_000,
            ), start=1)
        }),
    },
    "restaurant": {
        "revenue": MonthlyData(months={
            month: Decimal(value) for month, value in enumerate((
                2_700_000, 2_850_000, 3_100_000, 3_450_000,
                3_800_000, 4_250_000, 4_600_000, 4_500_000,
                4_050_000, 3_700_000, 3_300_000, 4_100_000,
            ), start=1)
        }),
        "expenses": MonthlyData(months={
            month: Decimal(value) for month, value in enumerate((
                2_180_000, 2_300_000, 2_460_000, 2_710_000,
                3_020_000, 3_400_000, 3_620_000, 3_570_000,
                3_250_000, 2_960_000, 2_700_000, 3_260_000,
            ), start=1)
        }),
    },
}

