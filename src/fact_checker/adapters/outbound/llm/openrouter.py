"""OpenRouter chat model construction via its OpenAI-compatible API."""

from langchain_openai import ChatOpenAI

from fact_checker.core.config import OpenRouterSettings


def create_openrouter_chat_model(settings: OpenRouterSettings) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.model,
        base_url=settings.base_url,
        api_key=settings.api_key,
        temperature=settings.temperature,
    )
