"""Unit tests for the deterministic RUB/USD converter."""

from decimal import Decimal

import pytest

from fact_checker.capabilities.data.converter import RUB_PER_USD
from fact_checker.capabilities.converter.exceptions import (
    InvalidCurrencyAmount,
    UnsupportedCurrency,
)
from fact_checker.capabilities.converter.service import CurrencyConverterService


@pytest.mark.parametrize(
    ("amount", "source", "target", "expected", "rate"),
    [
        (Decimal("900"), "RUB", "USD", Decimal("10.00"), Decimal(1) / Decimal(90)),
        (Decimal("10"), "USD", "RUB", Decimal("900.00"), Decimal("90")),
        (Decimal("1"), "RUB", "USD", Decimal("0.01"), Decimal(1) / Decimal(90)),
        (Decimal("0"), "USD", "RUB", Decimal("0.00"), Decimal("90")),
    ],
)
def test_conversion(
    amount: Decimal, source: str, target: str, expected: Decimal, rate: Decimal
) -> None:
    result = CurrencyConverterService(RUB_PER_USD).convert(
        amount, source, target  # type: ignore[arg-type]
    )
    assert result.amount == amount
    assert result.converted_amount == expected
    assert result.from_currency == source
    assert result.to_currency == target
    assert result.rate == rate


@pytest.mark.parametrize("amount", [Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_invalid_amount(amount: Decimal) -> None:
    with pytest.raises(InvalidCurrencyAmount):
        CurrencyConverterService(RUB_PER_USD).convert(amount, "RUB", "USD")


@pytest.mark.parametrize(("source", "target"), [("EUR", "RUB"), ("USD", "USD"), ("RUB", "RUB")])
def test_unsupported_currency_pair(source: str, target: str) -> None:
    with pytest.raises(UnsupportedCurrency):
        CurrencyConverterService(RUB_PER_USD).convert(
            Decimal("100"), source, target  # type: ignore[arg-type]
        )


def test_converter_uses_injected_rate() -> None:
    service = CurrencyConverterService(Decimal("100"))
    result = service.convert(Decimal("2"), "USD", "RUB")
    assert result.converted_amount == Decimal("200.00")
    assert result.rate == Decimal("100")


@pytest.mark.parametrize("rate", [Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_invalid_injected_rate(rate: Decimal) -> None:
    with pytest.raises(ValueError):
        CurrencyConverterService(rate)
