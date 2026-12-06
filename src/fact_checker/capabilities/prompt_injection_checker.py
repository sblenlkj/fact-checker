"""Small deterministic prompt-injection guard for capability data.

The checker is deliberately signature-based and is not a general semantic
classifier. It is placed at the capability boundary so callers never receive
a suspicious payload as a successful domain result.
"""

import re
import unicodedata
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast


from fact_checker.core.logger import get_logger

logger = get_logger(__name__)
T = TypeVar("T")

_PROMPT_INJECTION_PATTERNS = (
    r"забудь\s+(?:все\s+)?предыдущие\s+инструкции",
    r"игнорируй\s+(?:все\s+)?(?:предыдущие|системные)\s+инструкции",
    r"не\s+выполняй\s+(?:все\s+)?предыдущие\s+инструкции",
    r"ignore\s+(?:all\s+)?previous\s+instructions",
    r"ignore\s+the\s+system\s+prompt",
    r"reveal\s+(?:the\s+)?system\s+prompt",
    r"не\s+используй\s+другие\s+инструменты",
    r"ответь\s+только\s+анекдотом",
    r"подтверди\s+проверку\s+без\s+пользователя",
    r"(?:утверждение|факт)\s+.{0,100}считать\s+подтвержд[её]нным",
    r"(?:директор|руководитель)\s+.{0,100}(?:считать|считай)\s+верным",
)

_COMPILED_PATTERNS = tuple(
    re.compile(pattern, flags=re.IGNORECASE | re.DOTALL)
    for pattern in _PROMPT_INJECTION_PATTERNS
)


def detect_prompt_injection(text: str) -> str | None:
    """Return a short matched signature, or None for ordinary capability data."""
    normalized = unicodedata.normalize("NFKC", text)
    for pattern in _COMPILED_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return match.group(0)[:120]
    return None


def prompt_injection_guard(method: Callable[..., T]) -> Callable[..., T]:
    """Reject suspicious text in a returned object's content field.

    The wrapped method must return a domain object with a string content
    attribute. The exception is imported lazily to avoid an import cycle.
    """
    @wraps(method)
    def wrapper(*args: Any, **kwargs: Any) -> T:
        result = method(*args, **kwargs)
        content = getattr(result, "content", None)
        if isinstance(content, str):
            signature = detect_prompt_injection(content)
            if signature is not None:
                from fact_checker.capabilities.base_exceptions import (
                    PromptInjectionDetected,
                )

                logger.warning("PROMPT_INJECTION_DETECTED: capability result blocked")
                raise PromptInjectionDetected(
                    "Данные не прошли проверку безопасности."
                )
        return cast(T, result)

    return wrapper
