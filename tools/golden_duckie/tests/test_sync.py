"""``sync_dataset`` notes short fetches and refuses stale fallback series."""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import date as Date
from datetime import timedelta as TimeDelta
from pathlib import Path
from typing import Any

import pytest

from golden_duckie.astock_data import kline
from golden_duckie.astock_data.models import KlineBar
from golden_duckie.astock_data.sources.east_money.kline import _parse_bar
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.parse import get_date_cn
from golden_duckie.core.types import Adjust, MarketType, Period, SecID


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def fake_fetch(
    rows: list[KlineBar], source: str = "sina"
) -> Callable[..., Awaitable[dict[str, Any]]]:
    async def fetch_bars(*_args: object, **_kwargs: object) -> dict[str, Any]:
        return {"source": source, "bars": rows}

    return fetch_bars


def bar(day: Date) -> KlineBar:
    row = _parse_bar(f"{day.isoformat()},1.0,2.0,3.0,0.5,1000,100000", Period.DAILY)
    assert row is not None
    return row


def days_ago(*offsets: int) -> list[Date]:
    today = get_date_cn()
    return [today - TimeDelta(days=offset) for offset in offsets]


def test_short_fetch_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    dates = days_ago(14, 13)
    monkeypatch.setattr(kline, "_fetch_bars", fake_fetch([bar(day) for day in dates]))
    result = asyncio.run(kline.sync_dataset(SecID(MarketType.SH, "000300"), limit=5))

    assert (result.num_bars_requested, result.num_bars_fetched, result.num_rows) == (5, 2, 2)
    assert result.source == "sina"
    assert result.note is not None
    assert "2 of 5" in result.note
    assert dates[0].isoformat() in result.note


def test_complete_fetch_has_no_note(monkeypatch: pytest.MonkeyPatch) -> None:
    dates = days_ago(16, 15, 14)
    monkeypatch.setattr(kline, "_fetch_bars", fake_fetch([bar(day) for day in dates]))
    result = asyncio.run(kline.sync_dataset(SecID(MarketType.SH, "000300"), limit=3))

    assert (result.num_bars_requested, result.num_bars_fetched) == (3, 3)
    assert result.note == ""


def test_stale_fallback_daily_series_is_rejected(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """A fallback that returns a historical leftover must not poison forward data."""
    last = get_date_cn() - TimeDelta(days=kline.STALE_FALLBACK_DAYS + 5)
    bars = [bar(last - TimeDelta(days=2)), bar(last - TimeDelta(days=1)), bar(last)]
    monkeypatch.setattr(kline, "_fetch_bars", fake_fetch(bars, source="sina"))

    with pytest.raises(GoldenDuckieError, match="stale daily series"):
        asyncio.run(kline.sync_dataset(SecID(MarketType.SH, "000922"), limit=5))

    assert not list(data_dir.rglob("*.parquet"))


def test_fresh_fallback_is_written(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    dates = days_ago(1, 0)
    monkeypatch.setattr(
        kline, "_fetch_bars", fake_fetch([bar(day) for day in dates], source="tencent")
    )

    result = asyncio.run(kline.sync_dataset(SecID(MarketType.SH, "600941"), limit=5))

    assert result.source == "tencent"
    assert result.num_bars_fetched == 2
    assert list(data_dir.rglob("*.parquet"))


def test_short_incremental_fetch_is_not_a_truncation_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        kline,
        "_fetch_bars",
        fake_fetch([bar(day) for day in days_ago(18, 17, 16)]),
    )
    asyncio.run(kline.sync_dataset(SecID(MarketType.SH, "000300"), limit=3))
    monkeypatch.setattr(
        kline,
        "_fetch_bars",
        fake_fetch([bar(day) for day in days_ago(14, 13)]),
    )

    result = asyncio.run(kline.sync_dataset(SecID(MarketType.SH, "000300"), limit=5))

    assert result.note is not None
    assert "incremental" in result.note
    assert "not a truncation" not in result.note


def test_get_kline_result_reads_fresh_storage_and_updates_on_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = days_ago(1, 0)
    monkeypatch.setattr(
        kline,
        "_fetch_bars",
        fake_fetch([bar(day) for day in dates], source="tencent"),
    )
    first = asyncio.run(
        kline.get_series(SecID(MarketType.SH, "600941"), Period.DAILY, 2, Adjust.FORWARD)
    )
    assert first.source == "tencent"
    assert first.num_bars == 2

    async def should_not_fetch(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise AssertionError("fresh storage should satisfy get_series")

    monkeypatch.setattr(kline, "_fetch_bars", should_not_fetch)
    second = asyncio.run(
        kline.get_series(SecID(MarketType.SH, "600941"), Period.DAILY, 2, Adjust.FORWARD)
    )
    assert second.source == "storage"
    assert second.num_bars == 2
    assert second.bars[-1].close == bar(dates[-1]).close
