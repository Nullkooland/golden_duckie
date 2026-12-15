"""Per-stock research-report storage (flattened Parquet with forecast columns).

Management API:
- ``list_reports(secid=None)``: unified index entries.
- ``load_reports(secid, start_date=None, end_date=None)``: default full
  publish-date range, reconstructed as ``ResearchReportRecord`` objects.
- ``store_reports(secid, rows, ...)``: default incremental upsert by
  ``report_info_code`` (composite fallback when missing); explicit
  ``overwrite=True`` rewrites a publish-date range or the whole file.
"""

from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import (
    ForecastYear,
    ResearchForecast,
    ResearchReportRecord,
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


def _read_meta(data_path: Path, secid: SecID) -> SidecarMeta:
    meta = read_sidecar(_meta_path(data_path))
    if meta is not None:
        return meta
    return SidecarMeta(
        dataset=StockDataset.RESEARCH_REPORTS.value,
        identifier=f"{secid}:{StockDataset.RESEARCH_REPORTS.value}",
    )


def _file_updated_at(path: Path) -> DateTime:
    return DateTime.fromtimestamp(path.stat().st_mtime, tz=CN_TZ).replace(tzinfo=None)


_REPORT_COLUMNS: tuple[str, ...] = (
    "date",
    "title",
    "org",
    "rating",
    "previous_rating",
    "rating_change",
    "rating_change_code",
    "researcher",
    "industry",
    "forecast_this_year",
    "forecast_this_eps",
    "forecast_this_pe",
    "forecast_next_year",
    "forecast_next_eps",
    "forecast_next_pe",
    "forecast_year_after",
    "forecast_year_after_eps",
    "forecast_year_after_pe",
    "pdf_url",
    "report_info_code",
)

_REPORT_SCHEMA: dict[str, type | pl.DataType | None] = {
    "date": pl.Date,
    "title": pl.Utf8,
    "org": pl.Utf8,
    "rating": pl.Categorical,
    "previous_rating": pl.Categorical,
    "rating_change": pl.Categorical,
    "rating_change_code": pl.Int64,
    "researcher": pl.Utf8,
    "industry": pl.Categorical,
    "forecast_this_year": pl.Int64,
    "forecast_this_eps": pl.Float64,
    "forecast_this_pe": pl.Float64,
    "forecast_next_year": pl.Int64,
    "forecast_next_eps": pl.Float64,
    "forecast_next_pe": pl.Float64,
    "forecast_year_after": pl.Int64,
    "forecast_year_after_eps": pl.Float64,
    "forecast_year_after_pe": pl.Float64,
    "pdf_url": pl.Utf8,
    "report_info_code": pl.Utf8,
}


def load_num_reports_all(secid: SecID) -> int | None:
    """Return the upstream total-report count stored in the sidecar, if any."""
    path = _report_path(secid)
    meta = read_sidecar(_meta_path(path))
    if meta is None:
        return None
    raw = meta.extra.get("num_reports_all")
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        try:
            return int(raw)
        except ValueError:
            return None
    return None


def _report_path(secid: SecID) -> Path:
    return _secid_root(secid) / "research_reports.parquet"


def _record_from_row(row: ResearchReportRecord) -> dict[str, object]:
    return {
        "date": row.date,
        "title": row.title,
        "org": row.org,
        "rating": row.rating,
        "previous_rating": row.previous_rating,
        "rating_change": row.rating_change,
        "rating_change_code": row.rating_change_code,
        "researcher": row.researcher,
        "industry": row.industry,
        "forecast_this_year": row.forecast.this_year.year,
        "forecast_this_eps": row.forecast.this_year.eps,
        "forecast_this_pe": row.forecast.this_year.pe,
        "forecast_next_year": row.forecast.next_year.year,
        "forecast_next_eps": row.forecast.next_year.eps,
        "forecast_next_pe": row.forecast.next_year.pe,
        "forecast_year_after": row.forecast.year_after.year,
        "forecast_year_after_eps": row.forecast.year_after.eps,
        "forecast_year_after_pe": row.forecast.year_after.pe,
        "pdf_url": row.pdf_url,
        "report_info_code": row.report_info_code,
    }


def _rows_to_frame(rows: Iterable[ResearchReportRecord]) -> pl.DataFrame:
    records = [_record_from_row(row) for row in rows]
    if not records:
        return pl.DataFrame(schema=_REPORT_SCHEMA)
    return pl.DataFrame(records, schema=_REPORT_SCHEMA)


def _frame_to_rows(frame: pl.DataFrame) -> list[ResearchReportRecord]:
    rows: list[ResearchReportRecord] = []
    for raw in frame.to_dicts():
        rows.append(
            ResearchReportRecord(
                date=raw["date"],
                title=raw["title"],
                org=raw["org"],
                rating=raw["rating"],
                previous_rating=raw["previous_rating"],
                rating_change=raw["rating_change"],
                rating_change_code=raw["rating_change_code"],
                researcher=raw["researcher"],
                industry=raw["industry"],
                forecast=ResearchForecast(
                    this_year=ForecastYear(
                        year=int(raw["forecast_this_year"]),
                        eps=raw["forecast_this_eps"],
                        pe=raw["forecast_this_pe"],
                    ),
                    next_year=ForecastYear(
                        year=int(raw["forecast_next_year"]),
                        eps=raw["forecast_next_eps"],
                        pe=raw["forecast_next_pe"],
                    ),
                    year_after=ForecastYear(
                        year=int(raw["forecast_year_after"]),
                        eps=raw["forecast_year_after_eps"],
                        pe=raw["forecast_year_after_pe"],
                    ),
                ),
                pdf_url=raw["pdf_url"],
                report_info_code=raw["report_info_code"],
            )
        )
    return rows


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
    updated_at = meta.updated_at or _file_updated_at(path)
    return StockDataEntry(
        identifier=f"{secid}:{StockDataset.RESEARCH_REPORTS.value}",
        secid=secid,
        dataset=StockDataset.RESEARCH_REPORTS,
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


def list_reports(secid: SecID | None = None) -> list[StockDataEntry]:
    """List research-report storage entries with unified metadata."""
    if secid is not None:
        entries = _secid_root(secid)
        entry = _entry_for(secid, entries / "research_reports.parquet")
        return [entry] if entry is not None else []
    base = _stock_root()
    if not base.exists():
        return []
    results: list[StockDataEntry] = []
    for secid_dir in sorted(base.iterdir()):
        if not secid_dir.is_dir():
            continue
        try:
            entry_secid = parse_secid(secid_dir.name)
        except ValueError:
            continue
        entry = _entry_for(entry_secid, secid_dir / "research_reports.parquet")
        if entry is not None:
            results.append(entry)
    return results


def load_reports(
    secid: SecID,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> list[ResearchReportRecord]:
    """Load research-report rows, default full publish-date range."""
    path = _report_path(secid)
    if not path.exists():
        return []
    lf = pl.scan_parquet(path)
    if start_date is not None:
        lf = lf.filter(pl.col("date") >= start_date)
    if end_date is not None:
        lf = lf.filter(pl.col("date") <= end_date)
    frame = lf.sort("date", descending=True, nulls_last=True).collect()
    return _frame_to_rows(frame)


def store_reports(
    secid: SecID,
    rows: Iterable[ResearchReportRecord],
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
    name: str | None = None,
    source: str | None = None,
    num_reports_all: int | None = None,
) -> StockDataEntry:
    """Store/merge research-report rows and return the unified index entry."""
    path = _report_path(secid)
    incoming_rows = list(rows)
    incoming = _rows_to_frame(incoming_rows)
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
        combined = pl.concat([existing, incoming.lazy()]).with_columns(
            pl.when(pl.col("report_info_code").is_not_null() & (pl.col("report_info_code") != ""))
            .then(pl.col("report_info_code"))
            .otherwise(None)
            .alias("_code_key")
        )
        coded = combined.filter(pl.col("_code_key").is_not_null()).unique(
            subset=["_code_key"], keep="last"
        )
        uncoded = combined.filter(pl.col("_code_key").is_null()).unique(
            subset=["date", "org", "title"], keep="last"
        )
        combined = pl.concat([coded, uncoded]).drop("_code_key")
    frame = (
        combined.sort("date", descending=True, nulls_last=True).select(_REPORT_COLUMNS).collect()
    )
    write_parquet_atomic(frame, path)
    existing_meta = _read_meta(path, secid)
    existing_num_reports_all = existing_meta.extra.get("num_reports_all")
    resolved_num_reports_all = (
        num_reports_all if num_reports_all is not None else existing_num_reports_all
    )
    start_raw = frame["date"].min()
    end_raw = frame["date"].max()
    write_sidecar(
        _meta_path(path),
        SidecarMeta(
            dataset=StockDataset.RESEARCH_REPORTS.value,
            identifier=f"{secid}:{StockDataset.RESEARCH_REPORTS.value}",
            name=name if name is not None else existing_meta.name,
            source=source if source is not None else existing_meta.source,
            num_rows=frame.height,
            start_date=start_raw if isinstance(start_raw, Date) else None,
            end_date=end_raw if isinstance(end_raw, Date) else None,
            updated_at=get_now_cn(),
            extra={"num_reports_all": resolved_num_reports_all},
        ),
    )
    entry = _entry_for(secid, path)
    if entry is None:
        raise OSError(f"failed to write research-report storage: {path}")
    return entry


__all__ = [
    "list_reports",
    "load_reports",
    "store_reports",
]
