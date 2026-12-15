"""Local Parquet storage for China treasury yield curve and history.

Files:
- ``<data_root>/treasury/yield_curve.parquet``
- ``<data_root>/treasury/yield_history_<source>.parquet``

Management API:
- ``list_datasets()``: index entries with identifier, source, num_rows, dates, updated_at.
- ``load_curve(...)`` / ``load_history(...)``: default full
  date range, optional ``start_date`` / ``end_date``.
- ``store_curve(...)`` / ``store_history(...)``: default
  incremental upsert by date; ``overwrite=True`` with a date range replaces
  that range first (omitting both dates replaces the entire entry).
"""

from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.models import TreasuryYield, TreasuryYieldPoint
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn, parse_source_date

_TREASURY_DIR: str = "treasury"
_CURVE_FILE: str = "yield_curve.parquet"
_HISTORY_PREFIX: str = "yield_history_"
CURVE_IDENTIFIER: str = "yield_curve"


@dataclass(frozen=True, slots=True)
class _TreasuryStoreEntry:
    """Metadata index item for a stored treasury dataset."""

    identifier: str
    kind: str
    source: str | None
    updated_at: DateTime
    start_date: Date | None
    end_date: Date | None
    num_rows: int
    path: Path
    size_kb: float | None = None


def _root() -> Path:
    return get_settings().data_root() / _TREASURY_DIR


def _curve_path() -> Path:
    return _root() / _CURVE_FILE


def _history_path(source: str) -> Path:
    return _root() / f"{_HISTORY_PREFIX}{source}.parquet"


def _entry_for(
    path: Path,
    *,
    identifier: str,
    kind: str,
    source: str | None,
) -> _TreasuryStoreEntry | None:
    if not path.exists():
        return None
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
    stat = path.stat()
    return _TreasuryStoreEntry(
        identifier=identifier,
        kind=kind,
        source=source,
        updated_at=DateTime.fromtimestamp(stat.st_mtime, tz=CN_TZ).replace(tzinfo=None),
        start_date=info["first_date"] if isinstance(info["first_date"], Date) else None,
        end_date=info["last_date"] if isinstance(info["last_date"], Date) else None,
        num_rows=int(info["num_rows"] or 0),
        path=path,
        size_kb=round(stat.st_size / 1024, 1),
    )


def list_datasets() -> list[_TreasuryStoreEntry]:
    """List all treasury storage entries with identifier and metadata."""
    root = _root()
    if not root.exists():
        return []
    entries: list[_TreasuryStoreEntry] = []
    curve_entry = _entry_for(_curve_path(), identifier=CURVE_IDENTIFIER, kind="curve", source=None)
    if curve_entry is not None:
        entries.append(curve_entry)
    for path in sorted(root.glob(f"{_HISTORY_PREFIX}*.parquet")):
        source = path.stem.removeprefix(_HISTORY_PREFIX)
        entry = _entry_for(
            path,
            identifier=f"yield_history:{source}",
            kind="yield_history",
            source=source,
        )
        if entry is not None:
            entries.append(entry)
    return entries


def _filter_range(lf: pl.LazyFrame, start_date: Date | None, end_date: Date | None) -> pl.LazyFrame:
    if start_date is not None:
        lf = lf.filter(pl.col("date") >= start_date)
    if end_date is not None:
        lf = lf.filter(pl.col("date") <= end_date)
    return lf


def load_curve(
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> list[TreasuryYield]:
    """Load stored curve observations, default full date range."""
    path = _curve_path()
    if not path.exists():
        return []
    frame = _filter_range(pl.scan_parquet(path), start_date, end_date).sort("date").collect()
    rows: list[TreasuryYield] = []
    for row in frame.iter_rows(named=True):
        date_value = row.get("date")
        if not isinstance(date_value, Date):
            continue
        rows.append(
            TreasuryYield(
                ok=True,
                source=str(row.get("source") or ""),
                date=date_value,
                y2=row.get("y2"),
                y5=row.get("y5"),
                y10=row.get("y10"),
                y30=row.get("y30"),
                spread_10y_2y=row.get("spread_10y_2y"),
            )
        )
    return rows


def store_curve(
    result: TreasuryYield,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
) -> _TreasuryStoreEntry:
    """Store/upsert a yield curve observation."""
    path = _curve_path()
    if result.date is None:
        entry = _entry_for(path, identifier=CURVE_IDENTIFIER, kind="curve", source=result.source)
        if entry is not None:
            return entry
        return _TreasuryStoreEntry(
            identifier=CURVE_IDENTIFIER,
            kind="curve",
            source=result.source,
            updated_at=get_now_cn(),
            start_date=None,
            end_date=None,
            num_rows=0,
            path=path,
        )
    incoming = pl.DataFrame(
        {
            "date": [result.date],
            "source": [result.source],
            "y2": [result.y2],
            "y5": [result.y5],
            "y10": [result.y10],
            "y30": [result.y30],
            "spread_10y_2y": [result.spread_10y_2y],
        },
        schema={
            "date": pl.Date,
            "source": pl.Categorical,
            "y2": pl.Float64,
            "y5": pl.Float64,
            "y10": pl.Float64,
            "y30": pl.Float64,
            "spread_10y_2y": pl.Float64,
        },
    )
    existing = pl.scan_parquet(path) if path.exists() else None
    if existing is None:
        combined = incoming.lazy()
    elif overwrite:
        if start_date is None and end_date is None:
            combined = incoming.lazy()
        else:
            date_col = pl.col("date")
            keep = pl.lit(False)
            if start_date is not None:
                keep = keep | (date_col < start_date)
            if end_date is not None:
                keep = keep | (date_col > end_date)
            combined = pl.concat([existing.filter(keep), incoming.lazy()])
    else:
        combined = pl.concat([existing, incoming.lazy()], how="diagonal_relaxed")
    combined = (
        combined.unique(subset=["date", "source"], keep="last").sort(["date", "source"]).collect()
    )
    write_parquet_atomic(combined, path)
    entry = _entry_for(path, identifier=CURVE_IDENTIFIER, kind="curve", source=result.source)
    if entry is None:
        raise OSError(f"failed to write treasury curve storage: {path}")
    return entry


def load_history(
    source: str,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> list[TreasuryYieldPoint]:
    """Load one source's CN 10Y history, default full date range."""
    path = _history_path(source)
    if not path.exists():
        return []
    frame = _filter_range(pl.scan_parquet(path), start_date, end_date).sort("date").collect()
    points: list[TreasuryYieldPoint] = []
    for row in frame.iter_rows(named=True):
        date_value = row.get("date")
        if not isinstance(date_value, Date):
            parsed = parse_source_date(date_value)
            if parsed is None:
                continue
            date_value = parsed
        y10 = row.get("y10")
        if isinstance(y10, (int, float)):
            points.append(TreasuryYieldPoint(date=date_value, y10=float(y10)))
    return points


def store_history(
    source: str,
    points: list[TreasuryYieldPoint],
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
) -> _TreasuryStoreEntry:
    """Store/upsert CN 10Y history points for one source."""
    path = _history_path(source)
    incoming = pl.DataFrame(
        {
            "date": [point.date for point in points],
            "y10": [point.y10 for point in points],
        },
        schema={"date": pl.Date, "y10": pl.Float64},
    )
    existing = pl.scan_parquet(path) if path.exists() else None
    if existing is None:
        combined = incoming.lazy()
    elif overwrite:
        if start_date is None and end_date is None:
            combined = incoming.lazy()
        else:
            date_col = pl.col("date")
            keep = pl.lit(False)
            if start_date is not None:
                keep = keep | (date_col < start_date)
            if end_date is not None:
                keep = keep | (date_col > end_date)
            combined = pl.concat([existing.filter(keep), incoming.lazy()])
    else:
        combined = pl.concat([existing, incoming.lazy()], how="diagonal_relaxed")
    combined = combined.unique(subset=["date"], keep="last").sort("date").collect()
    write_parquet_atomic(combined, path)
    entry = _entry_for(
        path,
        identifier=f"yield_history:{source}",
        kind="yield_history",
        source=source,
    )
    if entry is None:
        raise OSError(f"failed to write treasury history storage: {path}")
    return entry


__all__ = [
    "list_datasets",
    "load_curve",
    "load_history",
    "store_curve",
    "store_history",
]
