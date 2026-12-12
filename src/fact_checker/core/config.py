"""Application configuration and provider-specific settings.

AppSettings is the public entry point: it eagerly validates the selected
providers while keeping disabled integrations optional.
"""

from functools import lru_cache
from typing import Any, Literal

from pydantic import PrivateAttr, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class _EnvSettings(BaseSettings):
    """Read process environment and the project's local dotenv file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class GigaChatSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="GIGACHAT_")

    credentials: SecretStr
    scope: str = "GIGACHAT_API_PERS"
    model: str = "GigaChat-2-Pro"
    embeddings_model: str = "Embeddings"
    verify_ssl_certs: bool = False


class OllamaSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="OLLAMA_")

    model: str = "gpt-oss:20b-cloud"
    base_url: str = "https://ollama.com"
    api_key: SecretStr
    temperature: float = 0.0


class OpenRouterSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="OPENROUTER_")

    api_key: SecretStr
    model: str
    base_url: str = "https://openrouter.ai/api/v1"
    temperature: float = 0.0


class LangfuseSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="LANGFUSE_")

    public_key: SecretStr
    secret_key: SecretStr
    base_url: str = "https://cloud.langfuse.com"


class TavilySettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="TAVILY_")

    api_key: SecretStr


LLMSettings = GigaChatSettings | OllamaSettings | OpenRouterSettings
EmbeddingsSettings = GigaChatSettings
TracingSettings = LangfuseSettings
InternetSearchSettings = TavilySettings


class Settings(_EnvSettings):
    """Select provider settings and validate enabled integrations at startup.

    Provider settings are derived from the selectors, not supplied by the LLM
    or deserialized as nested AppSettings fields.
    """

    llm_kind: Literal["gigachat", "ollama", "openrouter"] = "gigachat"

    embeddings_enabled: bool = False
    embeddings_kind: Literal["gigachat"] | None = None

    tracing_enabled: bool = False
    tracing_kind: Literal["langfuse"] | None = None

    internet_search_enabled: bool = False
    internet_search_kind: Literal["tavily"] | None = None

    _llm_settings: LLMSettings = PrivateAttr()
    _embeddings_settings: EmbeddingsSettings | None = PrivateAttr(default=None)
    _tracing_settings: TracingSettings | None = PrivateAttr(default=None)
    _internet_search_settings: InternetSearchSettings | None = PrivateAttr(
        default=None
    )

    def model_post_init(self, __context: Any) -> None:
        if self.llm_kind == "gigachat":
            self._llm_settings = GigaChatSettings() # type: ignore
        elif self.llm_kind == "ollama":
            self._llm_settings = OllamaSettings() # type: ignore
        elif self.llm_kind == "openrouter":
            self._llm_settings = OpenRouterSettings() # type: ignore
        else:
            raise ValueError(f"Unsupported LLM kind: {self.llm_kind}")

        if self.embeddings_enabled:
            if self.embeddings_kind is None:
                raise ValueError(
                    "EMBEDDINGS_KIND must be set when "
                    "EMBEDDINGS_ENABLED=true."
                )
            elif self.embeddings_kind == "gigachat":
                self._embeddings_settings = GigaChatSettings() # type: ignore
            else:
                raise ValueError(
                    "UNSUPPORTED EMBEDDINGS_KIND: "
                    f"{self.embeddings_kind}"
                )

        if self.tracing_enabled:
            if self.tracing_kind is None:
                raise ValueError(
                    "TRACING_KIND must be set when "
                    "TRACING_ENABLED=true."
                )
            if self.tracing_kind == "langfuse":
                self._tracing_settings = LangfuseSettings() # type: ignore
            else:
                raise ValueError(
                    "UNSUPPORTED TRACING_KIND: "
                    f"{self.tracing_kind}"
                )

        if self.internet_search_enabled:
            if self.internet_search_kind is None:
                raise ValueError(
                    "INTERNET_SEARCH_KIND must be set when "
                    "INTERNET_SEARCH_ENABLED=true."
                )
            if self.internet_search_kind == "tavily":
                self._internet_search_settings = TavilySettings() # type: ignore
            else:
                raise ValueError(
                    "UNSUPPORTED INTERNET_SEARCH_KIND: "
                    f"{self.internet_search_kind}"
                )

    @property
    def llm_settings(self) -> LLMSettings:
        return self._llm_settings

    @property
    def embeddings_settings(self) -> EmbeddingsSettings | None:
        return self._embeddings_settings

    @property
    def tracing_settings(self) -> TracingSettings | None:
        return self._tracing_settings

    @property
    def internet_search_settings(self) -> InternetSearchSettings | None:
        return self._internet_search_settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cache the application's validated settings for a process."""
    return Settings()
