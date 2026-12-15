"""Per-stock corporate event storage (Parquet under stock/<secid>/events).

Management API:
- ``list_events(...)``: unified index entries for dividend, holder-count and
  restricted-release event tables.
- ``load_events(secid, dataset, start_date=None, end_date=None)``: default full
  date range.
- ``store_events(...)``: default incremental upsert by event key; with
  ``overwrite=True`` removes existing rows in the requested date range first.
"""

from collections.abc import Iterable
from dataclasses import asdict
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path
from typing import cast

import polars as pl
from pydantic import TypeAdapter

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import (
    DividendRecord,
    RestrictedReleaseRecord,
    ShareholderCountRecord,
    StockEventKind,
)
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


def _stock_root() -> Path:
    return get_settings().data_root() / "stock"


def _secid_root(secid: SecID) -> Path:
    return _stock_root() / str(secid)


def _meta_path(data_path: Path) -> Path:
    return data_path.with_name(f"{data_path.name}.meta.json")


def _read_meta(data_path: Path, secid: SecID, dataset: StockDataset) -> SidecarMeta:
    meta = read_sidecar(_meta_path(data_path))
    if meta is not None:
        return meta
    return SidecarMeta(dataset=dataset.value, identifier=f"{secid}:{dataset.value}")


def _file_updated_at(path: Path) -> DateTime:
    return DateTime.fromtimestamp(path.stat().st_mtime, tz=CN_TZ).replace(tzinfo=None)


_EventRecord = DividendRecord | ShareholderCountRecord | RestrictedReleaseRecord

_EVENT_DATASETS: tuple[StockDataset, ...] = (
    StockDataset.DIVIDEND,
    StockDataset.NUM_SHAREHOLDERS,
    StockDataset.RESTRICTED_RELEASE,
)

_EVENT_MODELS: dict[StockDataset, type[_EventRecord]] = {
    StockDataset.DIVIDEND: DividendRecord,
    StockDataset.NUM_SHAREHOLDERS: ShareholderCountRecord,
    StockDataset.RESTRICTED_RELEASE: RestrictedReleaseRecord,
}
_EVENT_UNIQUE_COLUMNS: dict[StockDataset, tuple[str, ...]] = {
    StockDataset.DIVIDEND: ("report_date", "progress"),
    StockDataset.NUM_SHAREHOLDERS: ("end_date",),
    StockDataset.RESTRICTED_RELEASE: ("free_date", "share_type", "free_shares"),
}

_DIVIDEND_SCHEMA: dict[str, type | pl.DataType | None] = {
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
    "status": pl.Utf8,
}
_HOLDER_SCHEMA: dict[str, type | pl.DataType | None] = {
    "end_date": pl.Date,
    "prev_end_date": pl.Date,
    "num_shareholders": pl.Int64,
    "num_shareholders_prev": pl.Int64,
    "num_shareholders_changed": pl.Int64,
    "holder_change_ratio": pl.Float64,
    "price_change_ratio": pl.Float64,
    "avg_market_cap": pl.Float64,
    "avg_market_cap_text": pl.Utf8,
    "avg_hold_shares": pl.Float64,
    "total_market_cap": pl.Float64,
    "total_market_cap_text": pl.Utf8,
    "total_a_shares": pl.Int64,
    "notice_date": pl.Date,
    "share_change_reason": pl.Utf8,
}
_RESTRICTED_SCHEMA: dict[str, type | pl.DataType | None] = {
    "free_date": pl.Date,
    "free_shares": pl.Int64,
    "free_shares_text": pl.Utf8,
    "lift_market_cap": pl.Float64,
    "lift_market_cap_text": pl.Utf8,
    "share_type": pl.Categorical,
    "num_shareholders": pl.Int64,
    "float_ratio": pl.Float64,
    "total_ratio": pl.Float64,
    "return_before_20d": pl.Float64,
    "return_after_20d": pl.Float64,
}
_EVENT_SCHEMAS: dict[StockDataset, dict[str, type | pl.DataType | None]] = {
    StockDataset.DIVIDEND: _DIVIDEND_SCHEMA,
    StockDataset.NUM_SHAREHOLDERS: _HOLDER_SCHEMA,
    StockDataset.RESTRICTED_RELEASE: _RESTRICTED_SCHEMA,
}


def _dataset(value: StockDataset | StockEventKind) -> StockDataset:
    dataset = StockDataset(value.value) if isinstance(value, StockEventKind) else value
    if dataset not in _EVENT_DATASETS:
        raise ValueError(f"not an event dataset: {dataset.value}")
    return dataset


def _event_path(secid: SecID, dataset: StockDataset) -> Path:
    return _secid_root(secid) / "events" / f"{dataset.value}.parquet"


def _date_expr(dataset: StockDataset) -> pl.Expr:
    if dataset is StockDataset.DIVIDEND:
        return pl.coalesce(pl.col("report_date"), pl.col("ex_dividend_date"), pl.col("notice_date"))
    if dataset is StockDataset.NUM_SHAREHOLDERS:
        return pl.coalesce(pl.col("end_date"), pl.col("notice_date"))
    return pl.col("free_date")


def _align_frame_to_schema(
    frame: pl.DataFrame, schema: dict[str, type | pl.DataType | None]
) -> pl.DataFrame:
    """Add missing columns as typed nulls so old cached Parquet files stay mergeable."""
    exprs: list[pl.Expr] = []
    for name, dtype in schema.items():
        if name in frame.columns:
            expr = pl.col(name)
            if dtype is not None:
                expr = expr.cast(dtype)
            exprs.append(expr.alias(name))
        elif dtype is None:
            exprs.append(pl.lit(None).alias(name))
        else:
            exprs.append(pl.lit(None, dtype=cast(pl.DataType, dtype)).alias(name))
    return frame.select(exprs)


def _rows_to_frame(dataset: StockDataset, rows: Iterable[_EventRecord]) -> pl.DataFrame:
    schema = _EVENT_SCHEMAS[dataset]
    records = [asdict(row) for row in rows]
    if not records:
        return pl.DataFrame(schema=schema)
    return pl.DataFrame(records, schema=schema)


def _frame_to_rows(dataset: StockDataset, frame: pl.DataFrame) -> list[_EventRecord]:
    model_type = _EVENT_MODELS[dataset]
    adapter = TypeAdapter(model_type)
    return [adapter.validate_python(row) for row in frame.to_dicts()]


def _entry_for(secid: SecID, dataset: StockDataset, path: Path) -> StockDataEntry | None:
    if not path.exists():
        return None
    meta = _read_meta(path, secid, dataset)
    num_rows = meta.num_rows
    start_date = meta.start_date
    end_date = meta.end_date
    if num_rows is None or (num_rows > 0 and (start_date is None or end_date is None)):
        date_expr = _date_expr(dataset)
        info = (
            pl.scan_parquet(path)
            .select(
                pl.len().alias("num_rows"),
                date_expr.min().alias("first_date"),
                date_expr.max().alias("last_date"),
            )
            .collect()
            .row(0, named=True)
        )
        num_rows = int(info["num_rows"] or 0)
        start_date = info["first_date"] if isinstance(info["first_date"], Date) else None
        end_date = info["last_date"] if isinstance(info["last_date"], Date) else None
    stat = path.stat()
    updated_at = meta.updated_at or _file_updated_at(path)
    return StockDataEntry(
        identifier=f"{secid}:{dataset.value}",
        secid=secid,
        dataset=dataset,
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


def list_events(secid: SecID | None = None) -> list[StockDataEntry]:
    """List event storage entries with unified metadata."""
    if secid is not None:
        roots = [_secid_root(secid) / "events"]
    else:
        base = _stock_root()
        roots = list(base.glob("*/events")) if base.exists() else []
    entries: list[StockDataEntry] = []
    for root in roots:
        if not root.exists():
            continue
        entry_secid = secid if secid is not None else parse_secid(root.parent.name)
        for dataset in _EVENT_DATASETS:
            entry = _entry_for(entry_secid, dataset, root / f"{dataset.value}.parquet")
            if entry is not None:
                entries.append(entry)
    return entries


def load_events(
    secid: SecID,
    dataset: StockDataset | StockEventKind,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> list[_EventRecord]:
    """Load event rows, default full event date range."""
    chosen = _dataset(dataset)
    path = _event_path(secid, chosen)
    if not path.exists():
        return []
    date_col = _date_expr(chosen).alias("_event_date")
    lf = pl.scan_parquet(path).with_columns(date_col)
    if start_date is not None:
        lf = lf.filter(pl.col("_event_date") >= start_date)
    if end_date is not None:
        lf = lf.filter(pl.col("_event_date") <= end_date)
    selected = (
        lf.sort("_event_date", descending=True, nulls_last=True).drop("_event_date").collect()
    )
    selected = _align_frame_to_schema(selected, _EVENT_SCHEMAS[chosen])
    return _frame_to_rows(chosen, selected)


def store_events(
    secid: SecID,
    dataset: StockDataset | StockEventKind,
    rows: Iterable[_EventRecord],
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
    name: str | None = None,
    source: str | None = None,
) -> StockDataEntry:
    """Store/merge event rows and return the unified index entry."""
    chosen = _dataset(dataset)
    path = _event_path(secid, chosen)
    incoming_rows = list(rows)
    incoming = _rows_to_frame(chosen, incoming_rows)
    schema = _EVENT_SCHEMAS[chosen]
    existing = (
        _align_frame_to_schema(pl.read_parquet(path), schema).lazy() if path.exists() else None
    )
    if existing is None:
        combined = incoming.lazy()
    elif overwrite:
        if start_date is None and end_date is None:
            combined = incoming.lazy()
        else:
            date_col = _date_expr(chosen)
            keep = pl.lit(False)
            if start_date is not None:
                keep = keep | (date_col < start_date)
            if end_date is not None:
                keep = keep | (date_col > end_date)
            combined = pl.concat([existing.filter(keep), incoming.lazy()])
    else:
        combined = pl.concat([existing, incoming.lazy()]).unique(
            subset=list(_EVENT_UNIQUE_COLUMNS[chosen]), keep="last"
        )
    frame = (
        combined.sort(_date_expr(chosen), descending=True, nulls_last=True)
        .select(list(schema.keys()))
        .collect()
    )
    write_parquet_atomic(frame, path)
    existing_meta = _read_meta(path, secid, chosen)
    info = frame.select(
        _date_expr(chosen).min().alias("first_date"),
        _date_expr(chosen).max().alias("last_date"),
    ).row(0, named=True)
    write_sidecar(
        _meta_path(path),
        SidecarMeta(
            dataset=chosen.value,
            identifier=f"{secid}:{chosen.value}",
            name=name if name is not None else existing_meta.name,
            source=source if source is not None else existing_meta.source,
            num_rows=frame.height,
            start_date=info["first_date"] if isinstance(info["first_date"], Date) else None,
            end_date=info["last_date"] if isinstance(info["last_date"], Date) else None,
            updated_at=get_now_cn(),
            extra=existing_meta.extra,
        ),
    )
    entry = _entry_for(secid, chosen, path)
    if entry is None:
        raise OSError(f"failed to write event storage: {path}")
    return entry


__all__ = [
    "list_events",
    "load_events",
    "store_events",
]
