"""Local Parquet storage: list/load/store, range overwrite, dtypes, atomic writes."""

from collections.abc import Iterator
from datetime import date as Date
from pathlib import Path

import polars as pl
import pytest

from golden_duckie.astock_data import kline
from golden_duckie.astock_data.models import (
    KlineBar,
    KlineSeries,
    KlineShape,
    KlineStorageMetadata,
)
from golden_duckie.astock_data.presenters.kline import format_kline_series
from golden_duckie.astock_data.presenters.responses import KlineColumns
from golden_duckie.astock_data.storage import kline as kline_storage
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.errors import DatasetNotFoundError
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

SECID = SecID(MarketType.SH, "601899")


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def rows(*specs: tuple[str, float, float, float, float]) -> list[dict[str, object]]:
    return [
        {
            "timestamp": day,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1000 + index,
            "amount": 1_000_000.0 + index,
        }
        for index, (day, open_, high, low, close) in enumerate(specs)
    ]


def test_store_then_load_round_trip() -> None:
    summary = kline_storage.store_bars(
        SECID,
        rows(
            ("2026-01-05", 10.0, 10.5, 9.8, 10.2),
            ("2026-01-06", 10.2, 10.9, 10.1, 10.7),
        ),
        name="紫金矿业",
    )
    assert (summary.num_rows, summary.num_rows_added) == (2, 2)
    assert (summary.first_timestamp, summary.last_timestamp) == (Date(2026, 1, 5), Date(2026, 1, 6))

    frame = kline_storage.load_frame(SECID)
    assert frame.height == 2
    assert frame.schema["timestamp"] == pl.Date
    assert "code" not in frame.columns
    assert frame["name"].to_list() == ["紫金矿业", "紫金矿业"]
    assert frame["close"].to_list() == [10.2, 10.7]


def test_second_store_upserts_without_duplicates() -> None:
    kline_storage.store_bars(
        SECID,
        rows(
            ("2026-01-05", 10.0, 10.5, 9.8, 10.2),
            ("2026-01-06", 10.2, 10.9, 10.1, 10.7),
        ),
        name="紫金矿业",
    )
    summary = kline_storage.store_bars(
        SECID,
        rows(
            ("2026-01-06", 10.2, 11.1, 10.1, 11.0),
            ("2026-01-07", 11.0, 11.4, 10.9, 11.3),
        ),
        name="紫金矿业",
    )
    assert (summary.num_rows, summary.num_rows_added) == (3, 1)

    frame = kline_storage.load_frame(SECID)
    assert frame["close"].to_list() == [10.2, 11.0, 11.3], "the revised bar wins"


def test_load_range_and_overwrite_range() -> None:
    kline_storage.store_bars(
        SECID,
        rows(
            ("2026-01-05", 1.0, 1.0, 1.0, 1.0),
            ("2026-01-06", 2.0, 2.0, 2.0, 2.0),
            ("2026-01-07", 3.0, 3.0, 3.0, 3.0),
        ),
    )
    partial = kline_storage.load_frame(
        SECID, start_date=Date(2026, 1, 6), end_date=Date(2026, 1, 7)
    )
    assert partial["close"].to_list() == [2.0, 3.0]

    kline_storage.store_bars(
        SECID,
        rows(("2026-01-06", 9.0, 9.0, 9.0, 9.0)),
        start_date=Date(2026, 1, 6),
        end_date=Date(2026, 1, 7),
        overwrite=True,
    )
    assert kline_storage.load_frame(SECID)["close"].to_list() == [1.0, 9.0]


def test_intraday_bars_keep_a_beijing_timestamp() -> None:
    kline_storage.store_bars(
        SECID,
        [
            {"timestamp": "2026-01-05T09:35:00", "close": 10.0, "volume": 100},
            {"timestamp": "2026-01-05T09:40:00", "close": 10.1, "volume": 120},
        ],
        period=Period.MIN5,
    )
    frame = kline_storage.load_frame(SECID, Period.MIN5)
    assert isinstance(frame.schema["timestamp"], pl.Datetime)
    assert frame.schema["timestamp"].time_zone is None
    assert frame["timestamp"].to_list()[0].isoformat() == "2026-01-05T09:35:00"


def test_intraday_timestamps_must_be_naive_beijing() -> None:
    with pytest.raises(ValueError, match="Beijing"):
        kline_storage.store_bars(
            SECID,
            [{"timestamp": "2026-01-05T09:35:00+08:00", "close": 10.0}],
            period=Period.MIN5,
        )


def test_write_leaves_no_temp_files(data_dir: Path) -> None:
    kline_storage.store_bars(SECID, rows(("2026-01-05", 1.0, 1.0, 1.0, 1.0)))
    leftovers = [path.name for path in data_dir.rglob("*.tmp")]
    assert leftovers == []


def test_missing_dataset_raises_lookup_error() -> None:
    with pytest.raises(DatasetNotFoundError):
        kline_storage.load_frame(SecID(MarketType.SH, "600000"))


def test_list_kline_reports_identifier_and_metadata() -> None:
    kline_storage.store_bars(SECID, rows(("2026-01-05", 1.0, 1.0, 1.0, 1.0)), name="紫金矿业")
    stats = kline_storage.list_dataset_stats()
    assert len(stats) == 1
    assert stats[0].secid == SecID(MarketType.SH, "601899")
    assert stats[0].period == "daily"
    assert stats[0].adjust == "forward"
    assert stats[0].size_kb is not None
    assert stats[0].updated_at is not None


def test_load_series_uses_business_models_and_storage_metadata() -> None:
    kline_storage.store_bars(
        SECID,
        rows(
            ("2026-01-05", 10.0, 10.5, 9.8, 10.2),
            ("2026-01-06", 10.2, 10.9, 10.1, 10.7),
            ("2026-01-07", 11.0, 11.4, 10.9, 11.3),
        ),
        name="紫金矿业",
    )

    series = kline.load_series(SECID, limit=2)
    assert isinstance(series, KlineSeries)
    assert series.name == "紫金矿业"
    assert series.source == "storage"
    assert series.estimated_amount is False
    assert series.num_bars == 2
    assert series.has_more is True
    assert series.metadata == KlineStorageMetadata(num_rows_total=3, offset=0)
    assert all(isinstance(bar, KlineBar) for bar in series.bars)
    assert [bar.close for bar in series.bars] == [10.7, 11.3]

    older = kline.load_series(SECID, limit=2, offset=2)
    assert older.num_bars == 1
    assert older.has_more is False
    assert older.metadata == KlineStorageMetadata(num_rows_total=3, offset=2)
    assert [bar.close for bar in older.bars] == [10.2]

    columnar = format_kline_series(series, KlineShape.COLUMNS)
    assert isinstance(columnar.data, KlineColumns)
    assert set(columnar.data.columns) == {
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "amplitude",
        "change_ratio",
        "change",
        "turnover_rate",
        "settlement",
    }
    assert "name" not in columnar.data.columns
    assert columnar.num_bars == 2


def test_adjustments_do_not_overwrite_each_other() -> None:
    kline_storage.store_bars(SECID, rows(("2026-01-05", 1.0, 1.0, 1.0, 1.0)))
    kline_storage.store_bars(
        SECID,
        rows(("2026-01-05", 2.0, 2.0, 2.0, 2.0)),
        adjust=Adjust.NONE,
    )
    assert kline_storage.load_frame(SECID)["close"].to_list() == [1.0]
    assert kline_storage.load_frame(SECID, adjust=Adjust.NONE)["close"].to_list() == [2.0]
