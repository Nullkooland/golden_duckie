"""Old event Parquet files without new columns must remain mergeable."""

from collections.abc import Iterator
from datetime import date as Date
from pathlib import Path

import polars as pl
import pytest

from golden_duckie.astock_data.models import DividendRecord, DividendStatus
from golden_duckie.astock_data.storage.stock import events as event_storage
from golden_duckie.astock_data.storage.stock.models import StockDataset
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.types import MarketType, SecID

SECID = SecID(MarketType.SH, "600941")
_OLD_COLUMNS = {
    "report_date": pl.Date,
    "progress": pl.Categorical,
    "plan": pl.Utf8,
    "cash_dividend_per_10": pl.Float64,
    "dividend_yield": pl.Float64,
    "bonus_per_10": pl.Float64,
    "transfer_per_10": pl.Float64,
    "record_date": pl.Date,
    "ex_dividend_date": pl.Date,
    "notice_date": pl.Date,
    "eps": pl.Float64,
    "bps": pl.Float64,
    "net_profit_yoy": pl.Float64,
}


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def _row(status: DividendStatus | None) -> DividendRecord:
    return DividendRecord(
        report_date=Date(2025, 12, 31),
        progress="实施分配",
        plan="10派10元",
        cash_dividend_per_10=10.0,
        dividend_yield=0.03,
        bonus_per_10=None,
        transfer_per_10=None,
        record_date=Date(2026, 6, 1),
        ex_dividend_date=Date(2026, 6, 2),
        notice_date=Date(2026, 5, 20),
        eps=3.0,
        bps=20.0,
        net_profit_yoy=0.05,
        status=status,
    )


def test_store_events_merges_old_dividend_cache_without_status_columns(data_dir: Path) -> None:
    path = data_dir / "stock" / str(SECID) / "events" / "dividend.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    old = pl.DataFrame(
        [
            {
                "report_date": Date(2024, 12, 31),
                "progress": "实施分配",
                "plan": "10派8元",
                "cash_dividend_per_10": 8.0,
                "dividend_yield": 0.025,
                "bonus_per_10": None,
                "transfer_per_10": None,
                "record_date": Date(2025, 6, 1),
                "ex_dividend_date": Date(2025, 6, 2),
                "notice_date": Date(2025, 5, 20),
                "eps": 2.8,
                "bps": 18.0,
                "net_profit_yoy": 0.04,
            }
        ],
        schema=_OLD_COLUMNS,
    )
    old.write_parquet(path)

    event_storage.store_events(
        SECID,
        StockDataset.DIVIDEND,
        [_row(DividendStatus.IMPLEMENTED)],
        name="中国移动",
        source="east_money",
    )
    stored = event_storage.load_events(SECID, StockDataset.DIVIDEND)
    assert len(stored) == 2
    first = stored[0]
    assert isinstance(first, DividendRecord)
    assert first.status == "implemented"
    assert "status" in pl.read_parquet(path).columns
