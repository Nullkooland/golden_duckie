"""Per-stock announcement storage (Parquet under stock/<secid>/announcements.parquet)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import StockAnnouncementRecord
from golden_duckie.astock_data.storage.io import write_bytes_atomic, write_parquet_atomic
from golden_duckie.astock_data.storage.sidecar import SidecarMeta, read_sidecar, write_sidecar
from golden_duckie.astock_data.storage.stock.models import StockDataEntry, StockDataset
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn, parse_str
from golden_duckie.core.types import SecID

_SCHEMA: dict[str, type | pl.DataType | None] = {
    "date": pl.Date,
    "title": pl.Utf8,
    "category": pl.Utf8,
    "summary": pl.Utf8,
    "url": pl.Utf8,
    "pdf_url": pl.Utf8,
    "announcement_id": pl.Utf8,
}
_MAX_ROWS = 500


def quarter_label(announcement_date: Date) -> str:
    """Calendar fiscal-quarter label for announcement cache paths (e.g. 2026Q4)."""
    return f"{announcement_date.year}Q{(announcement_date.month - 1) // 3 + 1}"


def _safe_pdf_title(title: str) -> str:
    cleaned = _FILENAME_UNSAFE.sub("_", title).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = "announcement"
    if cleaned.lower().endswith(".pdf"):
        cleaned = cleaned[:-4]
    encoded = cleaned.encode("utf-8")
    if len(encoded) > _MAX_FILENAME_BYTES:
        cleaned = encoded[:_MAX_FILENAME_BYTES].decode("utf-8", errors="ignore").rstrip()
    return cleaned or "announcement"


def announcement_pdf_path(
    secid: SecID,
    announcement_date: Date,
    title: str,
) -> Path:
    """Canonical local PDF cache path: stock/<secid>/announcements/<quarter>/<title>.pdf."""
    filename = f"{_safe_pdf_title(title)}.pdf"
    return (
        _stock_root() / str(secid) / "announcements" / quarter_label(announcement_date) / filename
    )


def store_announcement_pdf(
    secid: SecID,
    announcement_date: Date,
    title: str,
    content: bytes,
) -> Path:
    """Persist one downloaded announcement PDF atomically and return its path."""
    path = announcement_pdf_path(secid, announcement_date, title)
    write_bytes_atomic(path, content)
    return path


_FILENAME_UNSAFE = re.compile(r'[\\/:*?"<>|\r\n\t]+')
_MAX_FILENAME_BYTES = 200


def _stock_root() -> Path:
    return get_settings().data_root() / "stock"


def _path(secid: SecID) -> Path:
    return _stock_root() / str(secid) / "announcements.parquet"


def _meta_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.meta.json")


def _rows_to_frame(rows: Iterable[StockAnnouncementRecord]) -> pl.DataFrame:
    records = [
        {
            "date": row.date,
            "title": row.title,
            "category": row.category,
            "summary": row.summary,
            "url": row.url,
            "pdf_url": row.pdf_url,
            "announcement_id": row.announcement_id,
        }
        for row in rows
    ]
    if not records:
        return pl.DataFrame(schema=_SCHEMA)
    return pl.DataFrame(records, schema=_SCHEMA)


def _frame_to_rows(frame: pl.DataFrame) -> list[StockAnnouncementRecord]:
    rows: list[StockAnnouncementRecord] = []
    for item in frame.iter_rows(named=True):
        rows.append(
            StockAnnouncementRecord(
                date=item.get("date") if isinstance(item.get("date"), Date) else None,
                title=parse_str(item.get("title")),
                category=parse_str(item.get("category")),
                summary=parse_str(item.get("summary")),
                url=parse_str(item.get("url")),
                pdf_url=parse_str(item.get("pdf_url")),
                announcement_id=parse_str(item.get("announcement_id")),
            )
        )
    return rows


def _entry_for(secid: SecID, path: Path) -> StockDataEntry | None:
    if not path.exists():
        return None
    meta = read_sidecar(_meta_path(path))
    if meta is None:
        stat = path.stat()
        meta = SidecarMeta(
            dataset=StockDataset.ANNOUNCEMENTS.value,
            identifier=f"{secid}:{StockDataset.ANNOUNCEMENTS.value}",
            updated_at=DateTime.fromtimestamp(stat.st_mtime, tz=CN_TZ).replace(tzinfo=None),
        )
    return StockDataEntry(
        identifier=f"{secid}:{StockDataset.ANNOUNCEMENTS.value}",
        secid=secid,
        dataset=StockDataset.ANNOUNCEMENTS,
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


def list_announcements(secid: SecID | None = None) -> list[StockDataEntry]:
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
        entry = _entry_for(entry_secid, secid_dir / "announcements.parquet")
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
        dataset=StockDataset.ANNOUNCEMENTS.value,
        identifier=f"{secid}:{StockDataset.ANNOUNCEMENTS.value}",
        updated_at=DateTime.fromtimestamp(path.stat().st_mtime, tz=CN_TZ).replace(tzinfo=None),
    )


def load_announcements(secid: SecID) -> list[StockAnnouncementRecord]:
    path = _path(secid)
    if not path.exists():
        return []
    rows = _frame_to_rows(pl.read_parquet(path))
    rows.sort(key=lambda row: row.date or Date.min, reverse=True)
    return rows


def store_announcements(
    secid: SecID,
    rows: Iterable[StockAnnouncementRecord],
    *,
    name: str | None = None,
    source: str | None = None,
    num_announcements_total: int | None = None,
    overwrite: bool = False,
) -> StockDataEntry:
    incoming = _rows_to_frame(rows)
    if incoming.height == 0:
        raise ValueError("no announcements to store")
    path = _path(secid)
    existing = pl.read_parquet(path) if path.exists() and not overwrite else None
    combined = (
        pl.concat([existing, incoming], how="diagonal_relaxed")
        if existing is not None
        else incoming
    )
    deduped = (
        combined.with_columns(
            pl.when(pl.col("announcement_id").is_not_null())
            .then(pl.col("announcement_id"))
            .otherwise(pl.col("date").cast(pl.Utf8) + "|" + pl.col("title"))
            .alias("_key")
        )
        .unique(subset=["_key"], keep="last")
        .drop("_key")
        .sort(["date", "announcement_id"], descending=[True, True])
        .head(_MAX_ROWS)
    )
    write_parquet_atomic(deduped, path)
    dates = deduped["date"]
    start_raw = dates.min() if deduped.height else None
    end_raw = dates.max() if deduped.height else None
    meta = SidecarMeta(
        dataset=StockDataset.ANNOUNCEMENTS.value,
        identifier=f"{secid}:{StockDataset.ANNOUNCEMENTS.value}",
        name=name,
        source=source,
        start_date=start_raw if isinstance(start_raw, Date) else None,
        end_date=end_raw if isinstance(end_raw, Date) else None,
        updated_at=get_now_cn(),
        num_rows=deduped.height,
        extra={"num_announcements_total": num_announcements_total}
        if num_announcements_total is not None
        else {},
    )
    write_sidecar(_meta_path(path), meta)
    entry = _entry_for(secid, path)
    if entry is None:
        raise OSError(f"failed to write announcements storage for {secid}")
    return entry


__all__ = [
    "announcement_pdf_path",
    "list_announcements",
    "load_announcements",
    "load_meta",
    "quarter_label",
    "store_announcement_pdf",
    "store_announcements",
]
