"""Deterministic currency conversion using a fixed synthetic rate."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .exceptions import InvalidCurrencyAmount, UnsupportedCurrency
from .models import Currency, CurrencyConversion

_CENT = Decimal("0.01")


class CurrencyConverterService:
    """Convert RUB↔USD using a documented, synthetic rate."""

    def __init__(self, rub_per_usd: Decimal) -> None:
        if not rub_per_usd.is_finite() or rub_per_usd <= 0:
            raise ValueError("Курс RUB за USD должен быть положительным конечным числом.")
        self._rub_per_usd = rub_per_usd

    def convert(
        self,
        amount: Decimal,
        from_currency: Currency,
        to_currency: Currency,
    ) -> CurrencyConversion:
        if not amount.is_finite() or amount < 0:
            raise InvalidCurrencyAmount("Сумма должна быть конечной и неотрицательной.")

        if {from_currency, to_currency} != {"RUB", "USD"}:
            raise UnsupportedCurrency("Поддерживаются только RUB ↔ USD.")

        if from_currency == "USD":
            rate = self._rub_per_usd
        else:
            rate = Decimal(1) / self._rub_per_usd

        try:
            converted_amount = (amount * rate).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )
        except InvalidOperation as exc:
            raise InvalidCurrencyAmount("Невозможно преобразовать сумму.") from exc

        return CurrencyConversion(
            amount=amount,
            from_currency=from_currency,
            to_currency=to_currency,
            converted_amount=converted_amount,
            rate=rate,
        )
