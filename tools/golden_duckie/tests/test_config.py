"""Configuration is validated once and fails with a readable message."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from golden_duckie.core.config import Settings, get_settings, reset_settings_cache
from golden_duckie.core.errors import ConfigError


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    reset_settings_cache()
    yield
    reset_settings_cache()


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "GOLDEN_DUCKIE_DATA_DIR",
        "GOLDEN_DUCKIE_LOG_LEVEL",
        "GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = get_settings()
    assert set(Settings.model_fields) == {
        "log_level",
        "log_format",
        "data_dir",
        "operation_timeout_seconds",
    }
    assert settings.operation_timeout_seconds == 120.0
    assert settings.log_level == "INFO"
    assert settings.data_root().name == "data"
    assert settings.charts_root() == settings.data_root() / "charts"


def test_charts_default_under_data_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path / "data"))
    settings = get_settings()
    assert settings.charts_root() == tmp_path / "data" / "charts"


def test_env_names_are_read(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GOLDEN_DUCKIE_LOG_LEVEL", "debug")
    monkeypatch.setenv("GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS", "3.5")
    settings = get_settings()
    assert settings.data_root() == tmp_path / "data"
    assert settings.charts_root() == tmp_path / "data" / "charts"
    assert settings.log_level == "DEBUG"
    assert settings.operation_timeout_seconds == 3.5


def test_invalid_number_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS", "15s")
    with pytest.raises(ConfigError, match="invalid golden_duckie configuration"):
        get_settings()


def test_log_level_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOLDEN_DUCKIE_LOG_LEVEL", "debug")
    assert get_settings().log_level == "DEBUG"


def test_out_of_range_timeout_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS", "-1")
    with pytest.raises(ConfigError):
        get_settings()
