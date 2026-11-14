"""Currency conversion contracts."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

Currency = Literal["RUB", "USD"]


class CurrencyConversion(BaseModel):
    amount: Decimal
    from_currency: Currency
    to_currency: Currency
    converted_amount: Decimal
    rate: Decimal  # 1 from_currency = rate units of to_currency
