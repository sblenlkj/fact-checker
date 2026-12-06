"""API-only settings; distinct from model/provider configuration."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8",
        env_prefix="FACT_CHECKER_", extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    fixture_mode: Literal["normal", "unavailable", "injected"] = "normal"
    app_db_path: Path = Path("data/app.sqlite3")
    checkpoint_db_path: Path = Path("data/checkpoints.sqlite3")
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_issuer: str = "fact-checker"
    jwt_ttl_minutes: int = Field(default=60, ge=1, le=1440)

    @model_validator(mode="after")
    def separate_databases(self) -> "ApiSettings":
        if self.app_db_path.resolve() == self.checkpoint_db_path.resolve():
            raise ValueError("Application and checkpoint databases must differ")
        return self
