"""Financial data errors."""

from fact_checker.capabilities.base_exceptions import (
    CapabilityDataNotFound,
    InvalidCapabilityArgument,
)


class UnknownFinancialCompany(InvalidCapabilityArgument):
    """Unknown company ID in the shared financial dataset."""


class InvalidFinancialPeriod(InvalidCapabilityArgument):
    """The month range is invalid."""


class UnknownFinancialMetric(InvalidCapabilityArgument):
    """The metric is not supported."""


class FinancialPeriodNotFound(CapabilityDataNotFound):
    """No synthetic figures are available for the requested range."""
