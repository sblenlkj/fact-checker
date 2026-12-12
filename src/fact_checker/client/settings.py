"""Client settings; fixture selection is independent of server credentials."""

from pydantic import AnyHttpUrl, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fact_checker.evaluation.dataset.contracts import FixtureMode


class ClientSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="FACT_CHECKER_EVAL_",
        extra="ignore",
    )

    normal_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8000")
    unavailable_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8001")
    injected_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8002")
    timeout_seconds: float = Field(default=300, gt=0)

    @model_validator(mode="after")
    def validate_servers(self) -> "ClientSettings":
        urls = [self.normal_url, self.unavailable_url, self.injected_url]
        if len(set(str(url).rstrip("/") for url in urls)) != len(urls):
            raise ValueError("The three fixture servers must have distinct URLs")
        if any(url.username or url.password or url.query or url.fragment for url in urls):
            raise ValueError("Server URLs must not contain credentials, query or fragment")
        return self

    def url_for(self, fixture: FixtureMode) -> str:
        return str({
            "normal": self.normal_url,
            "unavailable": self.unavailable_url,
            "injected": self.injected_url,
        }[fixture]).rstrip("/")
