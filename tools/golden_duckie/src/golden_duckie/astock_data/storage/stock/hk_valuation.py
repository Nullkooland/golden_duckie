"""Per-stock Hong Kong valuation storage (Parquet under stock/<secid>/hk_valuation.parquet)."""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import HKValuation
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.astock_data.storage.sidecar import SidecarMeta, read_sidecar, write_sidecar
from golden_duckie.astock_data.storage.stock.models import StockDataEntry, StockDataset
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn, parse_str
from golden_duckie.core.types import SecID

_SCHEMA: dict[str, type | pl.DataType | None] = {
    "report_date": pl.Date,
    "report_type": pl.Utf8,
    "pe_ttm": pl.Float64,
    "pb_ttm": pl.Float64,
    "eps_ttm": pl.Float64,
    "bps": pl.Float64,
    "total_market_cap_hkd": pl.Float64,
    "h_market_cap_hkd": pl.Float64,
    "total_shares": pl.Int64,
    "h_shares": pl.Int64,
    "dividend_yield": pl.Float64,
    "currency": pl.Utf8,
}


def _stock_root() -> Path:
    return get_settings().data_root() / "stock"


def _path(secid: SecID) -> Path:
    return _stock_root() / str(secid) / "hk_valuation.parquet"


def _meta_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.meta.json")


def _entry_for(secid: SecID, path: Path) -> StockDataEntry | None:
    if not path.exists():
        return None
    meta = read_sidecar(_meta_path(path))
    if meta is None:
        meta = SidecarMeta(
            dataset=StockDataset.HK_VALUATION.value,
            identifier=f"{secid}:{StockDataset.HK_VALUATION.value}",
            updated_at=DateTime.fromtimestamp(path.stat().st_mtime, tz=CN_TZ).replace(tzinfo=None),
        )
    return StockDataEntry(
        identifier=f"{secid}:{StockDataset.HK_VALUATION.value}",
        secid=secid,
        dataset=StockDataset.HK_VALUATION,
        params={},
        updated_at=meta.updated_at or get_now_cn(),
        source=meta.source,
        start_date=meta.start_date,
        end_date=meta.end_date,
        num_rows=meta.num_rows,
        path=path,
        size_kb=round(path.stat().st_size / 1024, 1),
        name=meta.name,
    )


def list_hk_valuations(secid: SecID | None = None) -> list[StockDataEntry]:
    """List storage entries for one stock or all stored stocks."""
    if secid is not None:
        entry = _entry_for(secid, _path(secid))
        return [entry] if entry is not None else []
    base = _stock_root()
    if not base.exists():
        return []
    entries: list[StockDataEntry] = []
    for secid_dir in sorted(base.iterdir()):
        if not secid_dir.is_dir():
            continue
        try:
            entry_secid = parse_secid(secid_dir.name)
        except ValueError:
            continue
        entry = _entry_for(entry_secid, secid_dir / "hk_valuation.parquet")
        if entry is not None:
            entries.append(entry)
    return entries


def load_entry(secid: SecID) -> StockDataEntry | None:
    return _entry_for(secid, _path(secid))


def load_hk_valuation(secid: SecID) -> HKValuation | None:
    path = _path(secid)
    if not path.exists():
        return None
    frame = pl.read_parquet(path)
    if frame.height == 0:
        return None
    row = frame.row(0, named=True)
    raw_date = row.get("report_date")
    return HKValuation(
        report_date=raw_date if isinstance(raw_date, Date) else None,
        report_type=parse_str(row.get("report_type")),
        pe_ttm=row.get("pe_ttm"),
        pb_ttm=row.get("pb_ttm"),
        eps_ttm=row.get("eps_ttm"),
        bps=row.get("bps"),
        total_market_cap_hkd=row.get("total_market_cap_hkd"),
        h_market_cap_hkd=row.get("h_market_cap_hkd"),
        total_shares=row.get("total_shares"),
        h_shares=row.get("h_shares"),
        dividend_yield=row.get("dividend_yield"),
        currency=parse_str(row.get("currency")),
    )


def store_hk_valuation(
    secid: SecID,
    valuation: HKValuation,
    *,
    source: str | None = None,
) -> StockDataEntry:
    path = _path(secid)
    frame = pl.DataFrame(
        [
            {
                "report_date": valuation.report_date,
                "report_type": valuation.report_type,
                "pe_ttm": valuation.pe_ttm,
                "pb_ttm": valuation.pb_ttm,
                "eps_ttm": valuation.eps_ttm,
                "bps": valuation.bps,
                "total_market_cap_hkd": valuation.total_market_cap_hkd,
                "h_market_cap_hkd": valuation.h_market_cap_hkd,
                "total_shares": valuation.total_shares,
                "h_shares": valuation.h_shares,
                "dividend_yield": valuation.dividend_yield,
                "currency": valuation.currency,
            }
        ],
        schema=_SCHEMA,
    )
    write_parquet_atomic(frame, path)
    meta = SidecarMeta(
        dataset=StockDataset.HK_VALUATION.value,
        identifier=f"{secid}:{StockDataset.HK_VALUATION.value}",
        source=source,
        start_date=valuation.report_date,
        end_date=valuation.report_date,
        updated_at=get_now_cn(),
        num_rows=1,
    )
    write_sidecar(_meta_path(path), meta)
    entry = _entry_for(secid, path)
    if entry is None:
        raise OSError(f"failed to write HK valuation storage for {secid}")
    return entry


__all__ = [
    "list_hk_valuations",
    "load_entry",
    "load_hk_valuation",
    "store_hk_valuation",
]
