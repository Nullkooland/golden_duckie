"""Local Parquet storage for spot-commodity benchmark series.

Files: ``<data_root>/commodity/<key>.parquet`` (date, price) plus a sidecar
``.meta.json`` carrying updated_at/source. Mirrors the treasury storage API:
``list_datasets``, ``load_series`` and ``store_series`` with incremental upsert
by date.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.models import CommodityPoint
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.astock_data.storage.sidecar import (
    SidecarMeta,
    read_sidecar,
    write_sidecar,
)
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn

_SCHEMA: dict[str, type | pl.DataType | None] = {"date": pl.Date, "price": pl.Float64}


@dataclass(frozen=True, slots=True)
class CommodityStoreEntry:
    """Metadata index item for one stored commodity benchmark series."""

    identifier: str
    updated_at: DateTime | None
    source: str | None
    num_rows: int
    start_date: Date | None
    end_date: Date | None
    path: Path


def _root() -> Path:
    return get_settings().data_root() / "commodity"


def _path(key: str) -> Path:
    return _root() / f"{key}.parquet"


def _meta_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.meta.json")


def _read_meta(key: str, path: Path) -> SidecarMeta:
    meta = read_sidecar(_meta_path(path))
    if meta is not None:
        return meta
    return SidecarMeta(dataset="commodity", identifier=key)


def list_datasets() -> list[CommodityStoreEntry]:
    root = _root()
    if not root.exists():
        return []
    out: list[CommodityStoreEntry] = []
    for path in sorted(root.glob("*.parquet")):
        key = path.stem
        meta = _read_meta(key, path)
        frame = pl.read_parquet(path)
        out.append(
            CommodityStoreEntry(
                identifier=key,
                updated_at=meta.updated_at,
                source=meta.source,
                num_rows=frame.height,
                start_date=meta.start_date,
                end_date=meta.end_date,
                path=path,
            )
        )
    return out


def _rows_to_frame(points: Iterable[CommodityPoint]) -> pl.DataFrame:
    records = [{"date": point.date, "price": point.price} for point in points]
    if not records:
        return pl.DataFrame(schema=_SCHEMA)
    return pl.DataFrame(records, schema=_SCHEMA)


def _frame_to_rows(frame: pl.DataFrame) -> list[CommodityPoint]:
    points: list[CommodityPoint] = []
    for row in frame.iter_rows(named=True):
        date_value = row.get("date")
        price_value = row.get("price")
        if not isinstance(date_value, Date) or not isinstance(price_value, (int, float)):
            continue
        points.append(CommodityPoint(date=date_value, price=float(price_value)))
    return points


def load_series(key: str) -> list[CommodityPoint]:
    path = _path(key)
    if not path.exists():
        return []
    return _frame_to_rows(pl.read_parquet(path))


def load_meta(key: str) -> SidecarMeta | None:
    path = _path(key)
    if not path.exists():
        return None
    meta = _read_meta(key, path)
    if meta.updated_at is None:
        stat = path.stat()
        meta = SidecarMeta(
            dataset=meta.dataset,
            identifier=meta.identifier,
            source=meta.source,
            start_date=meta.start_date,
            end_date=meta.end_date,
            updated_at=DateTime.fromtimestamp(stat.st_mtime, tz=CN_TZ).replace(tzinfo=None),
            extra=dict(meta.extra),
        )
    return meta


def store_series(
    key: str,
    points: Iterable[CommodityPoint],
    *,
    source: str | None = None,
    overwrite: bool = False,
) -> CommodityStoreEntry:
    incoming = list(points)
    if not incoming:
        raise ValueError("no commodity points to store")
    path = _path(key)
    existing = pl.read_parquet(path) if path.exists() and not overwrite else None
    combined = _rows_to_frame(incoming).lazy()
    if existing is not None:
        combined = pl.concat([existing.lazy(), combined], how="diagonal_relaxed")
    merged = combined.unique(subset=["date"], keep="last").sort("date").collect()
    write_parquet_atomic(merged, path)
    now = get_now_cn()
    dates = merged["date"]
    start_raw = dates.min() if merged.height else None
    end_raw = dates.max() if merged.height else None
    start_date = start_raw if isinstance(start_raw, Date) else None
    end_date = end_raw if isinstance(end_raw, Date) else None
    meta = SidecarMeta(
        dataset="commodity",
        identifier=key,
        source=source,
        start_date=start_date,
        end_date=end_date,
        updated_at=now,
        num_rows=merged.height,
    )
    write_sidecar(_meta_path(path), meta)
    return CommodityStoreEntry(
        identifier=key,
        updated_at=now,
        source=source,
        num_rows=merged.height,
        start_date=start_date,
        end_date=end_date,
        path=path,
    )


__all__ = [
    "CommodityStoreEntry",
    "list_datasets",
    "load_meta",
    "load_series",
    "store_series",
]
