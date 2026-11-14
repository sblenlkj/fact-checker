"""Ollama Cloud chat model construction."""

from langchain_ollama import ChatOllama

from fact_checker.core.config import OllamaSettings


def create_ollama_chat_model(settings: OllamaSettings) -> ChatOllama:
    return ChatOllama(
        model=settings.model,
        base_url=settings.base_url,
        temperature=settings.temperature,
        client_kwargs={
            "headers": {"Authorization": f"Bearer {settings.api_key.get_secret_value()}"}
        },
    )
