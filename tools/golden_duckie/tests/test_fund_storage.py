"""Fund NAV and stock fund-flow storage plus aggregation cache tests."""

import asyncio
from collections.abc import Iterator
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl
import pytest

from golden_duckie.astock_data import fund as fund_agg
from golden_duckie.astock_data.models import (
    FundNavPoint,
    StockFundFlow,
    StockFundFlowPoint,
)
from golden_duckie.astock_data.stock import fund_flow as fund_flow_agg
from golden_duckie.astock_data.storage import fund as nav_storage
from golden_duckie.astock_data.storage import stock as stock_storage
from golden_duckie.astock_data.storage.stock import fund_flow as flow_storage
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.parse import CN_TZ
from golden_duckie.core.types import MarketType, SecID

FUND_SECID = SecID(MarketType.OTC_FUND, "000961")
STOCK_SECID = SecID(MarketType.SH, "600941")
NOW = DateTime(2026, 12, 23, 12, tzinfo=CN_TZ)


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def _nav_points() -> list[FundNavPoint]:
    return [
        FundNavPoint(Date(2026, 12, 1), 1.1, 1.2, 1e-3),
        FundNavPoint(Date(2026, 12, 2), 1.2, 1.3, 2e-3),
        FundNavPoint(Date(2026, 12, 3), 1.3, 1.4, 3e-3),
    ]


def _flow_row(day: int, main_net: float) -> StockFundFlowPoint:
    return StockFundFlowPoint(
        date=Date(2026, 12, day),
        close=10.0,
        change_ratio=1e-2,
        main_net_inflow=main_net,
        main_net_inflow_text="",
        main_net_ratio=5e-2,
        super_large_net=100.0,
        super_large_net_ratio=1e-2,
        large_net=50.0,
        large_net_ratio=1e-2,
        medium_net=-20.0,
        medium_net_ratio=-5e-3,
        small_net=-30.0,
        small_net_ratio=-5e-3,
    )


def test_fund_nav_storage_range_and_overwrite(data_dir: Path) -> None:
    points = _nav_points()
    entry = nav_storage.store_points(
        FUND_SECID,
        points,
        name="测试基金",
        source="fund",
    )
    assert entry.identifier == str(FUND_SECID)
    assert entry.num_rows == 3
    assert entry.name == "测试基金"
    assert entry.start_date == Date(2026, 12, 1)
    assert entry.end_date == Date(2026, 12, 3)
    assert len(nav_storage.list_series()) == 1
    nav_schema = pl.scan_parquet(data_dir / "fund_nav" / f"{FUND_SECID}.parquet").collect_schema()
    assert nav_schema["date"] == pl.Date

    all_points = nav_storage.load_points(FUND_SECID)
    assert [point.nav for point in all_points] == [1.1, 1.2, 1.3]
    ranged = nav_storage.load_points(
        FUND_SECID, start_date=Date(2026, 12, 2), end_date=Date(2026, 12, 2)
    )
    assert [point.nav for point in ranged] == [1.2]

    nav_storage.store_points(
        FUND_SECID,
        [FundNavPoint(Date(2026, 12, 2), 1.25, 1.3, 0.2)],
    )
    merged = nav_storage.load_points(FUND_SECID)
    assert [point.nav for point in merged] == [1.1, 1.25, 1.3]

    nav_storage.store_points(
        FUND_SECID,
        [FundNavPoint(Date(2026, 12, 2), 1.5, 1.6, 0.4)],
        start_date=Date(2026, 12, 2),
        end_date=Date(2026, 12, 3),
        overwrite=True,
    )
    replaced = nav_storage.load_points(FUND_SECID)
    assert [point.nav for point in replaced] == [1.1, 1.5]


def test_fund_nav_aggregation_caches_full_history(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def fake_history(secid: SecID) -> tuple[str | None, list[FundNavPoint]]:
        nonlocal calls
        calls += 1
        assert secid == FUND_SECID
        return "测试基金", _nav_points()

    monkeypatch.setattr(fund_agg, "fetch_nav_history", fake_history)
    first = asyncio.run(fund_agg.get_nav_series(FUND_SECID, days=2))
    second = asyncio.run(fund_agg.get_nav_series(FUND_SECID, days=2))
    assert calls == 1
    assert first.num_points == 2
    assert first.num_points_available == 3
    assert [point.nav for point in first.points] == [1.2, 1.3]
    assert second.num_points_available == 3
    assert second.points == first.points
    assert len(nav_storage.load_points(FUND_SECID)) == 3


def test_stock_fund_flow_storage_range_and_overwrite(data_dir: Path) -> None:
    rows = [_flow_row(1, 100.0), _flow_row(2, 200.0), _flow_row(3, 300.0)]
    entry = flow_storage.store_points(
        STOCK_SECID,
        rows,
        name="测试移动",
        source="east_money",
    )
    assert entry.dataset.value == "fund_flow"
    assert entry.num_rows == 3
    assert entry.name == "测试移动"
    assert entry.start_date == Date(2026, 12, 1)
    assert entry.end_date == Date(2026, 12, 3)
    flow_schema = pl.scan_parquet(
        data_dir / "stock" / str(STOCK_SECID) / "fund_flow.parquet"
    ).collect_schema()
    assert flow_schema["date"] == pl.Date
    listed = stock_storage.list_data(STOCK_SECID)
    assert any(item.dataset.value == "fund_flow" for item in listed)

    all_rows = flow_storage.load_points(STOCK_SECID)
    assert [row.main_net_inflow for row in all_rows] == [100.0, 200.0, 300.0]
    ranged = flow_storage.load_points(
        STOCK_SECID, start_date=Date(2026, 12, 2), end_date=Date(2026, 12, 2)
    )
    assert [row.main_net_inflow for row in ranged] == [200.0]

    flow_storage.store_points(STOCK_SECID, [_flow_row(2, 250.0)])
    merged = flow_storage.load_points(STOCK_SECID)
    assert [row.main_net_inflow for row in merged] == [100.0, 250.0, 300.0]

    flow_storage.store_points(
        STOCK_SECID,
        [_flow_row(2, 500.0)],
        start_date=Date(2026, 12, 2),
        end_date=Date(2026, 12, 3),
        overwrite=True,
    )
    replaced = flow_storage.load_points(STOCK_SECID)
    assert [row.main_net_inflow for row in replaced] == [100.0, 500.0]


def test_stock_fund_flow_aggregation_caches_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    rows = [_flow_row(2, 200.0), _flow_row(3, 300.0)]

    async def fake_flow(secid: SecID, days: int) -> StockFundFlow:
        nonlocal calls
        calls += 1
        assert secid == STOCK_SECID
        assert days == 2
        return StockFundFlow(
            ok=True,
            secid=secid,
            name="测试移动",
            num_points=2,
            main_net_inflow_sum=500.0,
            main_net_inflow_sum_text="500.00",
            points=rows,
        )

    monkeypatch.setattr(fund_flow_agg.east_money, "fetch_stock_fund_flow", fake_flow)
    first = asyncio.run(fund_flow_agg.get_flow(STOCK_SECID, days=2))
    second = asyncio.run(fund_flow_agg.get_flow(STOCK_SECID, days=2))
    assert calls == 1
    assert first.num_points == 2
    assert first.main_net_inflow_sum == 500.0
    assert second.name == "测试移动"
    assert [row.main_net_inflow for row in second.points] == [200.0, 300.0]
    assert second.main_net_inflow_sum == 500.0
