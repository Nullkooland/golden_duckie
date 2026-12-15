"""Validated, process-wide configuration shared by all tools.

Only settings common to every tool live here: log format/level, the local data
root and the generic MCP operation deadline. Provider URLs, transport timing,
length limits, credentials and analysis assumptions belong to their owning
modules as module constants or private helpers.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from golden_duckie.core.errors import ConfigError

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogFormat = Literal["text", "json"]

_REPO_MARKER = Path("tools") / "golden_duckie"


class Settings(BaseSettings):
    """Environment-driven settings common to every tool."""

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=False,
        frozen=True,
        populate_by_name=True,
    )

    log_level: LogLevel = Field(
        "INFO",
        validation_alias="GOLDEN_DUCKIE_LOG_LEVEL",
        description="stderr log level",
    )
    log_format: LogFormat = Field(
        "text",
        validation_alias="GOLDEN_DUCKIE_LOG_FORMAT",
        description="stderr log format: text or single-line JSON",
    )

    data_dir: Path | None = Field(
        None,
        validation_alias="GOLDEN_DUCKIE_DATA_DIR",
        description="root of the local Parquet store",
    )
    operation_timeout_seconds: float = Field(
        120.0,
        gt=0,
        validation_alias="GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS",
        description="overall deadline for one workflow/tool operation",
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("log_format", mode="before")
    @classmethod
    def _lower_log_format(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    def data_root(self) -> Path:
        """Root of the local Parquet store."""
        if self.data_dir is not None:
            return self.data_dir.expanduser()
        return _project_root() / "data"

    def charts_root(self) -> Path:
        """Directory rendered chart pages are written to: <data_root>/charts."""
        return self.data_root() / "charts"


def _project_root() -> Path:
    """Find the workspace root: the nearest ancestor holding the package."""
    starts = (Path.cwd(), Path(__file__).resolve().parent)
    for start in starts:
        for base in (start, *start.parents):
            if (base / _REPO_MARKER).is_dir():
                return base
    return Path.cwd()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Validated settings for this process (cached after the first call)."""
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError(f"invalid golden_duckie configuration: {exc}") from exc


def reset_settings_cache() -> None:
    """Drop the cached settings (tests, or after mutating os.environ)."""
    get_settings.cache_clear()


__all__ = ["LogFormat", "LogLevel", "Settings", "get_settings", "reset_settings_cache"]
