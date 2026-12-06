"""Common expected errors raised by application capabilities."""


class CapabilityError(Exception):
    code = "CAPABILITY_ERROR"
    retryable = False


class InvalidCapabilityArgument(CapabilityError):
    code = "INVALID_ARGUMENT"


class CapabilityDataNotFound(CapabilityError):
    code = "NOT_FOUND"


class CapabilityUnavailable(CapabilityError):
    code = "SERVICE_UNAVAILABLE"
    retryable = True


class PromptInjectionDetected(CapabilityError):
    """Capability data contained a known prompt-injection signature."""

    code = "PROMPT_INJECTION_DETECTED"
    retryable = False
