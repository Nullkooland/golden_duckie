"""Validated, process-wide configuration for the polars_mcp server.

Environment variables are parsed once by pydantic-settings; invalid values
raise :class:`ConfigError` at startup instead of surfacing as bare
``ValueError`` tracebacks.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import ConfigError
from .models import DEFAULT_MAX_OUTPUT_CHARS

LogFormat = Literal["text", "json"]


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class Settings(BaseSettings):
    """Environment-driven settings for the polars_mcp server."""

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=False,
        frozen=True,
        populate_by_name=True,
    )

    log_level: LogLevel = Field(
        LogLevel.INFO,
        validation_alias="POLARS_MCP_LOG_LEVEL",
    )
    log_format: LogFormat = Field(
        "text",
        validation_alias="POLARS_MCP_LOG_FORMAT",
    )
    max_num_output_chars: int = Field(
        DEFAULT_MAX_OUTPUT_CHARS,
        ge=500,
        le=200_000,
        validation_alias="POLARS_MCP_MAX_OUTPUT_CHARS",
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("log_format", mode="before")
    @classmethod
    def _normalize_log_format(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Validated settings for this process (cached after the first call)."""
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError(f"invalid polars_mcp configuration: {exc}") from exc


def reset_settings_cache() -> None:
    """Drop the cached settings (tests, or after mutating ``os.environ``)."""
    get_settings.cache_clear()


__all__ = ["LogFormat", "LogLevel", "Settings", "get_settings", "reset_settings_cache"]
