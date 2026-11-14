"""Company knowledge errors."""

from fact_checker.capabilities.base_exceptions import (
    CapabilityUnavailable,
    InvalidCapabilityArgument,
)


class UnknownCompanyTopic(InvalidCapabilityArgument):
    """The requested topic is not supported."""


class CompanyKnowledgeUnavailable(CapabilityUnavailable):
    """Company knowledge source is unavailable for this run."""
