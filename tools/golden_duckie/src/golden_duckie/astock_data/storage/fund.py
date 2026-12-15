"""Local Parquet storage for OTC fund NAV history.

Layout: ``<data_root>/fund_nav/<secid>.parquet`` plus a sidecar ``.meta.json``.

Management API:
- ``list_series(secid=None)``: index entries with identifier, name, source,
  updated_at, num_rows and date range metadata.
- ``load_points(secid, start_date=None, end_date=None)``: default full range.
- ``store_points(secid, points, ...)``: default upsert by date; with
  ``overwrite=True`` removes existing rows in the requested date range first
  (omitting both dates replaces the whole fund series).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import FundNavPoint
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.astock_data.storage.sidecar import (
    SidecarMeta,
    read_sidecar,
    write_sidecar,
)
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn
from golden_duckie.core.types import SecID

_SCHEMA: dict[str, type | pl.DataType | None] = {
    "date": pl.Date,
    "nav": pl.Float64,
    "cum_nav": pl.Float64,
    "daily_return": pl.Float64,
}


@dataclass(frozen=True, slots=True)
class FundNavStoreEntry:
    """Metadata index item for one stored OTC fund NAV series."""

    identifier: str
    secid: SecID
    name: str | None
    source: str | None
    updated_at: DateTime
    start_date: Date | None
    end_date: Date | None
    num_rows: int
    path: Path
    size_kb: float | None = None


def _root() -> Path:
    return get_settings().data_root() / "fund_nav"


def _nav_path(secid: SecID) -> Path:
    return _root() / f"{secid}.parquet"


def _meta_path(data_path: Path) -> Path:
    return data_path.with_name(f"{data_path.name}.meta.json")


def _read_meta(data_path: Path, secid: SecID) -> SidecarMeta:
    meta = read_sidecar(_meta_path(data_path))
    if meta is not None:
        return meta
    return SidecarMeta(dataset="fund_nav", identifier=str(secid))


def _rows_to_frame(points: Iterable[FundNavPoint]) -> pl.DataFrame:
    records = [
        {
            "date": point.date,
            "nav": point.nav,
            "cum_nav": point.cum_nav,
            "daily_return": point.daily_return,
        }
        for point in points
    ]
    if not records:
        return pl.DataFrame(schema=_SCHEMA)
    return pl.DataFrame(records, schema=_SCHEMA)


def _frame_to_points(frame: pl.DataFrame) -> list[FundNavPoint]:
    points: list[FundNavPoint] = []
    for row in frame.iter_rows(named=True):
        date_value = row["date"]
        nav_value = row["nav"]
        if not isinstance(date_value, Date) or not isinstance(nav_value, (int, float)):
            continue
        points.append(
            FundNavPoint(
                date=date_value,
                nav=float(nav_value),
                cum_nav=float(row["cum_nav"]) if isinstance(row["cum_nav"], (int, float)) else None,
                daily_return=float(row["daily_return"])
                if isinstance(row["daily_return"], (int, float))
                else None,
            )
        )
    return points


def _entry_for(secid: SecID, path: Path) -> FundNavStoreEntry | None:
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
    return FundNavStoreEntry(
        identifier=str(secid),
        secid=secid,
        name=meta.name,
        source=meta.source,
        updated_at=updated_at,
        start_date=start_date,
        end_date=end_date,
        num_rows=num_rows,
        path=path,
        size_kb=round(stat.st_size / 1024, 1),
    )


def list_series(secid: SecID | None = None) -> list[FundNavStoreEntry]:
    """List stored OTC fund NAV series metadata."""
    if secid is not None:
        entry = _entry_for(secid, _nav_path(secid))
        return [entry] if entry is not None else []
    root = _root()
    if not root.exists():
        return []
    entries: list[FundNavStoreEntry] = []
    for path in sorted(root.glob("*.parquet")):
        try:
            entry_secid = parse_secid(path.stem)
        except ValueError:
            continue
        entry = _entry_for(entry_secid, path)
        if entry is not None:
            entries.append(entry)
    return entries


def load_points(
    secid: SecID,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> list[FundNavPoint]:
    """Load unit-NAV history, default full date range."""
    path = _nav_path(secid)
    if not path.exists():
        return []
    lf = pl.scan_parquet(path)
    if start_date is not None:
        lf = lf.filter(pl.col("date") >= start_date)
    if end_date is not None:
        lf = lf.filter(pl.col("date") <= end_date)
    frame = lf.sort("date").collect()
    return _frame_to_points(frame)


def store_points(
    secid: SecID,
    points: Iterable[FundNavPoint],
    *,
    name: str | None = None,
    source: str | None = None,
    unit: str | None = None,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
) -> FundNavStoreEntry:
    """Store/merge OTC fund NAV points and return the index entry."""
    path = _nav_path(secid)
    incoming = _rows_to_frame(points)
    if incoming.height == 0:
        raise ValueError("no fund NAV rows to store")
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
            dataset="fund_nav",
            identifier=str(secid),
            name=name if name is not None else existing_meta.name,
            source=source if source is not None else existing_meta.source,
            unit=unit if unit is not None else existing_meta.unit,
            num_rows=frame.height,
            start_date=start_raw if isinstance(start_raw, Date) else None,
            end_date=end_raw if isinstance(end_raw, Date) else None,
            updated_at=get_now_cn(),
        ),
    )
    entry = _entry_for(secid, path)
    if entry is None:
        raise OSError(f"failed to write fund NAV storage: {path}")
    return entry


__all__ = [
    "FundNavStoreEntry",
    "list_series",
    "load_points",
    "store_points",
]
