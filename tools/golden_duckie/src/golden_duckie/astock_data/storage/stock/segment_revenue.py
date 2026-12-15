"""Per-stock segment-revenue storage (Parquet under stock/<secid>/segment_revenue.parquet)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import SegmentRevenueRow, SegmentSplitType
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.astock_data.storage.sidecar import SidecarMeta, read_sidecar, write_sidecar
from golden_duckie.astock_data.storage.stock.models import StockDataEntry, StockDataset
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn, parse_str
from golden_duckie.core.types import SecID

_SCHEMA: dict[str, type | pl.DataType | None] = {
    "report_date": pl.Date,
    "report_type": pl.Utf8,
    "split_type": pl.Utf8,
    "item_name": pl.Utf8,
    "revenue": pl.Float64,
    "revenue_text": pl.Utf8,
    "revenue_ratio": pl.Float64,
    "cost": pl.Float64,
    "cost_text": pl.Utf8,
    "gross_profit": pl.Float64,
    "gross_margin": pl.Float64,
    "total_revenue": pl.Float64,
}


def _stock_root() -> Path:
    return get_settings().data_root() / "stock"


def _path(secid: SecID) -> Path:
    return _stock_root() / str(secid) / "segment_revenue.parquet"


def _meta_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.meta.json")


def _rows_to_frame(rows: Iterable[SegmentRevenueRow]) -> pl.DataFrame:
    records = [
        {
            "report_date": row.report_date,
            "report_type": row.report_type,
            "split_type": row.split_type.value if row.split_type is not None else None,
            "item_name": row.item_name,
            "revenue": row.revenue,
            "revenue_text": row.revenue_text,
            "revenue_ratio": row.revenue_ratio,
            "cost": row.cost,
            "cost_text": row.cost_text,
            "gross_profit": row.gross_profit,
            "gross_margin": row.gross_margin,
            "total_revenue": row.total_revenue,
        }
        for row in rows
    ]
    if not records:
        return pl.DataFrame(schema=_SCHEMA)
    return pl.DataFrame(records, schema=_SCHEMA)


def _parse_split_type(value: object) -> SegmentSplitType | None:
    raw = parse_str(value)
    if raw is None:
        return None
    try:
        return SegmentSplitType(raw)
    except ValueError:
        return None


def _frame_to_rows(frame: pl.DataFrame) -> list[SegmentRevenueRow]:
    rows: list[SegmentRevenueRow] = []
    for item in frame.iter_rows(named=True):
        rows.append(
            SegmentRevenueRow(
                report_date=item.get("report_date")
                if isinstance(item.get("report_date"), Date)
                else None,
                report_type=parse_str(item.get("report_type")),
                split_type=_parse_split_type(item.get("split_type")),
                item_name=parse_str(item.get("item_name")),
                revenue=item.get("revenue"),
                revenue_text=parse_str(item.get("revenue_text")) or "",
                revenue_ratio=item.get("revenue_ratio"),
                cost=item.get("cost"),
                cost_text=parse_str(item.get("cost_text")) or "",
                gross_profit=item.get("gross_profit"),
                gross_margin=item.get("gross_margin"),
                total_revenue=item.get("total_revenue"),
            )
        )
    return rows


def _entry_for(secid: SecID, path: Path) -> StockDataEntry | None:
    if not path.exists():
        return None
    meta = read_sidecar(_meta_path(path))
    if meta is None:
        meta = SidecarMeta(
            dataset=StockDataset.SEGMENT_REVENUE.value,
            identifier=f"{secid}:{StockDataset.SEGMENT_REVENUE.value}",
            updated_at=DateTime.fromtimestamp(path.stat().st_mtime, tz=CN_TZ).replace(tzinfo=None),
        )
    return StockDataEntry(
        identifier=f"{secid}:{StockDataset.SEGMENT_REVENUE.value}",
        secid=secid,
        dataset=StockDataset.SEGMENT_REVENUE,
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


def list_segment_revenue(secid: SecID | None = None) -> list[StockDataEntry]:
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
        entry = _entry_for(entry_secid, secid_dir / "segment_revenue.parquet")
        if entry is not None:
            entries.append(entry)
    return entries


def load_meta(secid: SecID) -> SidecarMeta | None:
    path = _path(secid)
    if not path.exists():
        return None
    meta = read_sidecar(_meta_path(path))
    if meta is not None:
        return meta
    return SidecarMeta(
        dataset=StockDataset.SEGMENT_REVENUE.value,
        identifier=f"{secid}:{StockDataset.SEGMENT_REVENUE.value}",
        updated_at=DateTime.fromtimestamp(path.stat().st_mtime, tz=CN_TZ).replace(tzinfo=None),
    )


def load_segment_revenue(secid: SecID) -> list[SegmentRevenueRow]:
    path = _path(secid)
    if not path.exists():
        return []
    rows = _frame_to_rows(pl.read_parquet(path))
    rows.sort(
        key=lambda row: int(row.report_date.toordinal()) if row.report_date else 0, reverse=True
    )
    return rows


def store_segment_revenue(
    secid: SecID,
    rows: Iterable[SegmentRevenueRow],
    *,
    requested_periods: int,
    name: str | None = None,
    source: str | None = None,
    overwrite: bool = False,
) -> StockDataEntry:
    incoming = _rows_to_frame(rows)
    if incoming.height == 0:
        raise ValueError("no segment revenue rows to store")
    path = _path(secid)
    existing = pl.read_parquet(path) if path.exists() and not overwrite else None
    combined = (
        pl.concat([existing, incoming], how="diagonal_relaxed")
        if existing is not None
        else incoming
    )
    deduped = combined.unique(subset=["report_date", "split_type", "item_name"], keep="last").sort(
        "report_date", descending=True
    )
    write_parquet_atomic(deduped, path)
    dates = deduped["report_date"]
    start_raw = dates.min() if deduped.height else None
    end_raw = dates.max() if deduped.height else None
    old_meta = read_sidecar(_meta_path(path))
    existing_periods = old_meta.extra.get("requested_periods") if old_meta is not None else None
    resolved_periods = (
        max(int(existing_periods), requested_periods)
        if isinstance(existing_periods, (int, float))
        else requested_periods
    )
    meta = SidecarMeta(
        dataset=StockDataset.SEGMENT_REVENUE.value,
        identifier=f"{secid}:{StockDataset.SEGMENT_REVENUE.value}",
        name=name,
        source=source,
        start_date=start_raw if isinstance(start_raw, Date) else None,
        end_date=end_raw if isinstance(end_raw, Date) else None,
        updated_at=get_now_cn(),
        num_rows=deduped.height,
        extra={"requested_periods": resolved_periods},
    )
    write_sidecar(_meta_path(path), meta)
    entry = _entry_for(secid, path)
    if entry is None:
        raise OSError(f"failed to write segment revenue storage for {secid}")
    return entry


__all__ = [
    "list_segment_revenue",
    "load_meta",
    "load_segment_revenue",
    "store_segment_revenue",
]
