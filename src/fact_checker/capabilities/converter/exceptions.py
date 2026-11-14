"""Currency conversion errors."""

from fact_checker.capabilities.base_exceptions import (
    InvalidCapabilityArgument,
)


class UnsupportedCurrency(InvalidCapabilityArgument):
    """Only RUB/USD conversion is supported."""


class InvalidCurrencyAmount(InvalidCapabilityArgument):
    """The amount is invalid."""
