"""Company knowledge errors."""

from fact_checker.capabilities.base_exceptions import (
    CapabilityUnavailable,
    InvalidCapabilityArgument,
)


class UnknownCompanyTopic(InvalidCapabilityArgument):
    """The requested topic is not supported."""


class UnknownCompany(InvalidCapabilityArgument):
    """Unknown company ID in the shared company knowledge dataset."""


class CompanyKnowledgeUnavailable(CapabilityUnavailable):
    """Company knowledge source is unavailable for this run."""
