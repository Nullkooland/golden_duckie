"""Commodity benchmark aggregation: validation, partial failure and stale fallback."""

import asyncio
from collections.abc import Iterator
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path
from typing import Any, cast

import pytest

from golden_duckie.astock_data import commodity
from golden_duckie.astock_data.models import CommodityKey, CommodityPoint, CommoditySeries
from golden_duckie.astock_data.storage import commodity as commodity_storage
from golden_duckie.astock_data.storage.commodity import CommodityStoreEntry
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError, SourceUnavailableError
from golden_duckie.core.parse import CN_TZ


@pytest.fixture(autouse=True)
def isolated_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    commodity._CACHE.clear()
    commodity._CACHE_LOCKS.clear()
    yield
    commodity._CACHE.clear()
    commodity._CACHE_LOCKS.clear()
    reset_settings_cache()


def test_get_prices_rejects_invalid_days_and_keys() -> None:
    with pytest.raises(InvalidInputError, match="days"):
        asyncio.run(commodity.get_prices(days=0))
    with pytest.raises(InvalidInputError, match="unknown commodity"):
        asyncio.run(commodity.get_prices(cast(Any, ["bogus"])))


def test_fetch_series_serves_stale_storage_when_upstream_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    points = [
        CommodityPoint(date=Date(2026, 12, 1), price=1.5),
        CommodityPoint(date=Date(2026, 12, 2), price=1.6),
    ]
    entry = commodity_storage.store_series("sulfur", points, source=commodity.SOURCE_NAME)
    assert isinstance(entry, CommodityStoreEntry)
    assert entry.num_rows == 2
    listed = commodity_storage.list_datasets()
    assert len(listed) == 1
    assert isinstance(listed[0], CommodityStoreEntry)
    assert listed[0].identifier == "sulfur"
    monkeypatch.setattr(
        commodity_storage,
        "load_meta",
        lambda key: commodity_storage.SidecarMeta(
            dataset="commodity",
            identifier=key,
            updated_at=DateTime(2020, 1, 1, tzinfo=CN_TZ).replace(tzinfo=None),
        ),
    )

    async def unavailable(key: CommodityKey) -> tuple[list[CommodityPoint], str | None]:
        raise SourceUnavailableError(f"offline: {key.value}")

    monkeypatch.setattr(commodity.shengyishe, "fetch_points", unavailable)
    series = asyncio.run(commodity.fetch_series(CommodityKey.SULFUR))
    assert [row.price for row in series.points] == [1.5, 1.6]
    assert series.stale is True
    assert series.warning is not None


def test_get_prices_keeps_successful_quotes_when_one_series_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    points = [
        CommodityPoint(date=Date(2026, 12, 1), price=2.0),
        CommodityPoint(date=Date(2026, 12, 2), price=2.2),
    ]

    async def fake_fetch(key: CommodityKey) -> CommoditySeries:
        if key is CommodityKey.SULFUR:
            raise SourcePayloadError("upstream down")
        return CommoditySeries(points=points)

    monkeypatch.setattr(commodity, "fetch_series", fake_fetch)
    result = asyncio.run(commodity.get_prices([CommodityKey.SULFUR, CommodityKey.UREA], days=2))
    assert result.num_quotes == 1
    assert result.quotes[0].commodity == "urea"
    assert result.quotes[0].latest_price == 2.2
    assert result.quotes[0].num_points == 2
    assert result.note is not None
    assert "失败" in result.note
    assert result.stale is False


def test_get_prices_marks_stale_quotes(monkeypatch: pytest.MonkeyPatch) -> None:
    points = [
        CommodityPoint(date=Date(2026, 12, 1), price=2.0),
        CommodityPoint(date=Date(2026, 12, 2), price=2.2),
    ]

    async def fake_fetch(key: CommodityKey) -> CommoditySeries:
        del key
        return CommoditySeries(points=points, stale=True, warning="使用本地缓存，数据可能滞后")

    monkeypatch.setattr(commodity, "fetch_series", fake_fetch)
    result = asyncio.run(commodity.get_prices([CommodityKey.SULFUR], days=2))
    assert result.stale is True
    assert result.quotes[0].stale is True
    assert result.note is not None
    assert "本地缓存" in result.note
