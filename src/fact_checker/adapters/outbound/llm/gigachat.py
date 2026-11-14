"""GigaChat model construction; provider configuration stays in core/config.py."""

from langchain_gigachat.chat_models import GigaChat

from fact_checker.core.config import GigaChatSettings


def create_gigachat_chat_model(settings: GigaChatSettings) -> GigaChat:
    return GigaChat(
        credentials=settings.credentials.get_secret_value(),
        scope=settings.scope,
        model=settings.model,
        verify_ssl_certs=settings.verify_ssl_certs,
    )
