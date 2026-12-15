"""Window statistics over stored data, including columns the source leaves null.

Sina index bars carry no turnover amount, so ``amount`` is an all-null column in
the store. Every aggregate over it must come back as ``None``, not raise.
"""

import asyncio
from collections.abc import Iterator
from datetime import date as Date
from pathlib import Path

import polars as pl
import pytest

from golden_duckie.astock_analysis import metrics
from golden_duckie.astock_data.storage import kline as kline_storage
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.types import Adjust, MarketType, Period, SecID
from golden_duckie.workflows import technical


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def series(*values: float | None) -> pl.Series:
    return pl.Series("amount", list(values), dtype=pl.Float64)


def test_mean_of_an_all_null_column_is_none() -> None:
    assert metrics._mean(series(None, None)) is None
    assert metrics._mean(series()) is None


def test_mean_ignores_nulls_and_nans() -> None:
    assert metrics._mean(series(1.0, None, 3.0)) == 2.0
    assert metrics._mean(series(float("nan"), 4.0)) == 4.0


def test_sum_of_an_all_null_column_is_none() -> None:
    assert metrics._sum(series(None, None)) is None
    assert metrics._sum(series(1.5, None, 2.5)) == 4.0


def test_window_stats_survives_a_source_without_amount() -> None:
    kline_storage.store_bars(
        SecID(MarketType.SH, "000001"),
        [
            {
                "timestamp": "2026-11-24",
                "open": 3567.8,
                "high": 3585.2,
                "low": 3539.0,
                "close": 3548.4,
                "volume": 4.9e10,
            },
            {
                "timestamp": "2026-11-25",
                "open": 3522.6,
                "high": 3526.3,
                "low": 3468.7,
                "close": 3476.5,
                "volume": 4.7e10,
            },
            {
                "timestamp": "2026-11-26",
                "open": 3490.1,
                "high": 3497.8,
                "low": 3455.0,
                "close": 3476.9,
                "volume": 4.5e10,
            },
        ],
    )
    result = asyncio.run(
        technical.get_kline_window_stats(
            SecID(MarketType.SH, "000001"), Period.DAILY, Adjust.FORWARD, None, None, 3
        )
    )

    assert result.avg_amount is None
    assert result.total_amount is None
    assert result.avg_volume is not None
    assert result.return_ratio is not None
    assert result.window.start_timestamp == Date(2026, 11, 24)
