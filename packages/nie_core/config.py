"""Application settings from environment variables (prefix ``NIE_``) and ``.env``."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

_URL_PASSWORD = re.compile(r"(://[^:/@\s]+:)([^@/\s]+)(@)")


def mask_url(url: str) -> str:
    """Hide the password part of a connection URL."""
    return _URL_PASSWORD.sub(r"\1***\3", url)


def _alias(name: str) -> AliasChoices:
    """Accept both NIE_<NAME> and the bare <NAME> in the environment or .env."""
    return AliasChoices(f"NIE_{name}", name)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NIE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        env_ignore_empty=True,
    )

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # What the API, the worker and the CLIs connect with (the app role, when one is set up).
    database_url: str
    # The owner connection for migrations and the role bootstrap; unset means database_url.
    migration_database_url: str | None = None
    # The least-privilege runtime role; without a password it is not created.
    app_db_user: str = "nie_app"
    app_db_password: SecretStr | None = None
    data_root: Path = Path("./data")
    api_cors_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    # Host headers the API accepts. Anything else is refused, which blocks DNS-rebinding attacks
    # from a web page against this local, unauthenticated API. Add your name if you rename it.
    api_allowed_hosts: list[str] = ["127.0.0.1", "localhost", "testserver"]

    # Global limits, enforced across API and worker processes.
    max_llm_concurrency: int = Field(2, ge=1, le=16)
    max_deep_reasoning_jobs: int = Field(1, ge=1, le=4)
    max_extraction_workers: int = Field(2, ge=1, le=8)
    max_parser_workers: int = Field(2, ge=1, le=8)
    max_active_analysis_projects: int = Field(1, ge=1, le=4)
    max_upload_bytes: int = Field(200 * 1024 * 1024, ge=1024)

    worker_heartbeat_seconds: float = Field(10.0, gt=0)
    worker_stale_seconds: float = Field(45.0, gt=0)
    worker_poll_seconds: float = Field(2.0, gt=0)
    run_stale_seconds: float = Field(120.0, gt=0)

    # LLM gateway. The key comes only from the environment / .env, never from the API.
    llm_provider: Literal["openai_compat", "mock"] = "openai_compat"
    llm_base_url: str = Field("https://api.deepseek.com", validation_alias=_alias("LLM_BASE_URL"))
    llm_api_key: SecretStr | None = Field(None, validation_alias=_alias("LLM_API_KEY"))
    llm_model_writer: str = Field(
        "deepseek-flash",
        validation_alias=AliasChoices(
            "NIE_LLM_MODEL_WRITER", "LLM_MODEL_WRITER", "NIE_LLM_MODEL", "LLM_MODEL"
        ),
    )
    llm_model_editor: str | None = Field(None, validation_alias=_alias("LLM_MODEL_EDITOR"))
    # The judge must be a different model from the writer.
    llm_model_judge: str = Field("deepseek-v4-pro", validation_alias=_alias("LLM_MODEL_JUDGE"))
    llm_thinking: Literal["", "disabled", "enabled"] = Field(
        "disabled", validation_alias=_alias("LLM_THINKING")
    )
    llm_budget_usd: float = Field(5.0, gt=0, le=1000, validation_alias=_alias("LLM_BUDGET_USD"))
    llm_price_in: float | None = Field(None, ge=0, validation_alias=_alias("LLM_PRICE_IN"))
    llm_price_out: float | None = Field(None, ge=0, validation_alias=_alias("LLM_PRICE_OUT"))
    llm_timeout_seconds: float = Field(300.0, gt=0)
    # Settle DeepSeek calls at the cache-hit price for cached input and half price off-peak.
    # Reservations always assume the dearest case; this only changes what is recorded as spent.
    llm_offpeak_pricing: bool = True
    # DeepSeek's peak hours, UTC, Monday to Friday ("01-04,06-10" = 08-11 and 13-17 in Vietnam).
    llm_peak_hours_utc: str = "01-04,06-10"
    # Write two drafts of a scene at the same time (halves the waiting, same cost).
    writing_parallel_drafts: bool = False

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_level(cls, value: Any) -> Any:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _price_pair(self) -> Settings:
        if (self.llm_price_in is None) != (self.llm_price_out is None):
            raise ValueError("NIE_LLM_PRICE_IN và NIE_LLM_PRICE_OUT phải được đặt cùng nhau.")
        return self

    @field_validator("llm_peak_hours_utc", mode="after")
    @classmethod
    def _peak_hours(cls, value: str) -> str:
        from nie_core.llm.pricing import peak_windows

        peak_windows(value)  # raises on a bad spec
        return value

    @field_validator("llm_base_url", mode="after")
    @classmethod
    def _base_url_has_a_scheme_and_host(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("NIE_LLM_BASE_URL phải là địa chỉ http(s):// có tên máy chủ.")
        return value.strip()

    @field_validator("data_root", mode="after")
    @classmethod
    def _absolute_root(cls, value: Path) -> Path:
        return value.expanduser().resolve()

    @property
    def owner_database_url(self) -> str:
        return self.migration_database_url or self.database_url

    @property
    def database_name(self) -> str | None:
        return make_url(self.database_url).database

    @property
    def originals_dir(self) -> Path:
        return self.data_root / "originals"

    @property
    def parsed_dir(self) -> Path:
        return self.data_root / "parsed"

    @property
    def exports_dir(self) -> Path:
        return self.data_root / "exports"

    @property
    def checkpoints_dir(self) -> Path:
        return self.data_root / "checkpoints"

    @property
    def cache_dir(self) -> Path:
        return self.data_root / "cache"

    @property
    def backups_dir(self) -> Path:
        return self.data_root / "backups"

    def redacted(self) -> dict[str, Any]:
        """Settings safe to show in diagnostics (no passwords, no API key)."""
        data = self.model_dump(mode="json")
        data["database_url"] = mask_url(self.database_url)
        if self.migration_database_url:
            data["migration_database_url"] = mask_url(self.migration_database_url)
        data["app_db_password"] = "[SET]" if self.app_db_password else None
        data["llm_api_key"] = "[SET]" if self.llm_api_key else None
        return data


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


def reset_settings_cache() -> None:
    get_settings.cache_clear()
