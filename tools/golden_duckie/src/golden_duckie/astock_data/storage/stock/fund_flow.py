"""Per-stock fund-flow storage (Parquet under stock/<secid>/fund_flow.parquet).

Management API:
- ``list_entries(secid=None)``: unified index entries with date range,
  source, name and updated_at metadata.
- ``load_points(secid, start_date=None, end_date=None)``: default full range.
- ``store_points(...)``: default upsert by trading date; ``overwrite=True``
  replaces existing rows in the requested date range first.
"""

from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import StockFundFlowPoint
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.astock_data.storage.sidecar import (
    SidecarMeta,
    read_sidecar,
    write_sidecar,
)
from golden_duckie.astock_data.storage.stock.models import StockDataEntry, StockDataset
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn
from golden_duckie.core.types import SecID

_SCHEMA: dict[str, type | pl.DataType | None] = {
    "date": pl.Date,
    "close": pl.Float64,
    "change_ratio": pl.Float64,
    "main_net_inflow": pl.Float64,
    "main_net_inflow_text": pl.Utf8,
    "main_net_ratio": pl.Float64,
    "super_large_net": pl.Float64,
    "super_large_net_ratio": pl.Float64,
    "large_net": pl.Float64,
    "large_net_ratio": pl.Float64,
    "medium_net": pl.Float64,
    "medium_net_ratio": pl.Float64,
    "small_net": pl.Float64,
    "small_net_ratio": pl.Float64,
}


def _stock_root() -> Path:
    return get_settings().data_root() / "stock"


def _flow_path(secid: SecID) -> Path:
    return _stock_root() / str(secid) / "fund_flow.parquet"


def _meta_path(data_path: Path) -> Path:
    return data_path.with_name(f"{data_path.name}.meta.json")


def _read_meta(data_path: Path, secid: SecID) -> SidecarMeta:
    meta = read_sidecar(_meta_path(data_path))
    if meta is not None:
        return meta
    return SidecarMeta(
        dataset=StockDataset.FUND_FLOW.value,
        identifier=f"{secid}:{StockDataset.FUND_FLOW.value}",
    )


def _rows_to_frame(rows: Iterable[StockFundFlowPoint]) -> pl.DataFrame:
    records = [
        {
            "date": row.date,
            "close": row.close,
            "change_ratio": row.change_ratio,
            "main_net_inflow": row.main_net_inflow,
            "main_net_inflow_text": row.main_net_inflow_text,
            "main_net_ratio": row.main_net_ratio,
            "super_large_net": row.super_large_net,
            "super_large_net_ratio": row.super_large_net_ratio,
            "large_net": row.large_net,
            "large_net_ratio": row.large_net_ratio,
            "medium_net": row.medium_net,
            "medium_net_ratio": row.medium_net_ratio,
            "small_net": row.small_net,
            "small_net_ratio": row.small_net_ratio,
        }
        for row in rows
    ]
    if not records:
        return pl.DataFrame(schema=_SCHEMA)
    return pl.DataFrame(records, schema=_SCHEMA)


def _frame_to_rows(frame: pl.DataFrame) -> list[StockFundFlowPoint]:
    result: list[StockFundFlowPoint] = []
    for row in frame.iter_rows(named=True):
        date_value = row["date"]
        if not isinstance(date_value, Date):
            continue
        result.append(
            StockFundFlowPoint(
                date=date_value,
                close=row["close"],
                change_ratio=row["change_ratio"],
                main_net_inflow=row["main_net_inflow"],
                main_net_inflow_text=str(row["main_net_inflow_text"] or ""),
                main_net_ratio=row["main_net_ratio"],
                super_large_net=row["super_large_net"],
                super_large_net_ratio=row["super_large_net_ratio"],
                large_net=row["large_net"],
                large_net_ratio=row["large_net_ratio"],
                medium_net=row["medium_net"],
                medium_net_ratio=row["medium_net_ratio"],
                small_net=row["small_net"],
                small_net_ratio=row["small_net_ratio"],
            )
        )
    return result


def _entry_for(secid: SecID, path: Path) -> StockDataEntry | None:
    if not path.exists():
        return None
    meta = _read_meta(path, secid)
    num_rows = meta.num_rows
    start_date = meta.start_date
    end_date = meta.end_date
    if num_rows is None or (num_rows > 0 and (start_date is None or end_date is None)):
        info = (
            pl.scan_parquet(path)
            .select(
                pl.len().alias("num_rows"),
                pl.col("date").min().alias("first_date"),
                pl.col("date").max().alias("last_date"),
            )
            .collect()
            .row(0, named=True)
        )
        num_rows = int(info["num_rows"] or 0)
        start_date = info["first_date"] if isinstance(info["first_date"], Date) else None
        end_date = info["last_date"] if isinstance(info["last_date"], Date) else None
    stat = path.stat()
    updated_at = meta.updated_at or DateTime.fromtimestamp(stat.st_mtime, tz=CN_TZ).replace(
        tzinfo=None
    )
    return StockDataEntry(
        identifier=f"{secid}:{StockDataset.FUND_FLOW.value}",
        secid=secid,
        dataset=StockDataset.FUND_FLOW,
        params={},
        updated_at=updated_at,
        source=meta.source,
        start_date=start_date,
        end_date=end_date,
        num_rows=num_rows,
        path=path,
        size_kb=round(stat.st_size / 1024, 1),
        name=meta.name,
    )


def list_entries(secid: SecID | None = None) -> list[StockDataEntry]:
    """List fund-flow storage entries with unified metadata."""
    if secid is not None:
        entry = _entry_for(secid, _flow_path(secid))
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
        entry = _entry_for(entry_secid, secid_dir / "fund_flow.parquet")
        if entry is not None:
            entries.append(entry)
    return entries


def load_points(
    secid: SecID,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> list[StockFundFlowPoint]:
    """Load daily stock fund-flow rows, default full date range."""
    path = _flow_path(secid)
    if not path.exists():
        return []
    lf = pl.scan_parquet(path)
    if start_date is not None:
        lf = lf.filter(pl.col("date") >= start_date)
    if end_date is not None:
        lf = lf.filter(pl.col("date") <= end_date)
    frame = lf.sort("date").collect()
    return _frame_to_rows(frame)


def store_points(
    secid: SecID,
    rows: Iterable[StockFundFlowPoint],
    *,
    name: str | None = None,
    source: str | None = None,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
) -> StockDataEntry:
    """Store/merge daily fund-flow rows and return the unified index entry."""
    path = _flow_path(secid)
    incoming = _rows_to_frame(rows)
    if incoming.height == 0:
        raise ValueError("no stock fund-flow rows to store")
    existing = pl.scan_parquet(path) if path.exists() else None
    if existing is None:
        combined = incoming.lazy()
    elif overwrite:
        if start_date is None and end_date is None:
            combined = incoming.lazy()
        else:
            keep = pl.lit(False)
            if start_date is not None:
                keep = keep | (pl.col("date") < start_date)
            if end_date is not None:
                keep = keep | (pl.col("date") > end_date)
            combined = pl.concat([existing.filter(keep), incoming.lazy()])
    else:
        combined = pl.concat([existing, incoming.lazy()], how="diagonal_relaxed")
    frame = (
        combined.unique(subset=["date"], keep="last")
        .sort("date")
        .select(list(_SCHEMA.keys()))
        .collect()
    )
    write_parquet_atomic(frame, path)
    existing_meta = _read_meta(path, secid)
    start_raw = frame["date"].min()
    end_raw = frame["date"].max()
    write_sidecar(
        _meta_path(path),
        SidecarMeta(
            dataset=StockDataset.FUND_FLOW.value,
            identifier=f"{secid}:{StockDataset.FUND_FLOW.value}",
            name=name if name is not None else existing_meta.name,
            source=source if source is not None else existing_meta.source,
            num_rows=frame.height,
            start_date=start_raw if isinstance(start_raw, Date) else None,
            end_date=end_raw if isinstance(end_raw, Date) else None,
            updated_at=get_now_cn(),
            extra=existing_meta.extra,
        ),
    )
    entry = _entry_for(secid, path)
    if entry is None:
        raise OSError(f"failed to write stock fund-flow storage: {path}")
    return entry


__all__ = [
    "list_entries",
    "load_points",
    "store_points",
]
