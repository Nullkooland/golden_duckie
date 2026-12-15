"""Local Parquet storage for K-line history.

One file per instrument / period / adjustment:

    <data_root>/kline/adjust=forward/period=daily/1.601899.parquet

Management API:
- ``list_dataset_stats()``: index entries with secid, period, adjust, row counts and timestamps.
- ``load_frame(...)``: load one entry as a Polars DataFrame, default full date range.
- ``load_page(...)``: paged slice of stored bars plus storage metadata.
- ``store_bars(...)``: incremental upsert by default; ``overwrite=True`` with a
  date range (or ``start_date=end_date=None`` for the whole entry) replaces the
  old range before writing the incoming rows.
"""

from collections.abc import Iterable, Mapping
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.limits import MAX_NUM_LOAD_BARS, check_limit
from golden_duckie.astock_data.models import (
    DatasetStats,
    KlineStorageMetadata,
    KlineStorageSummary,
)
from golden_duckie.astock_data.storage.io import write_parquet_atomic
from golden_duckie.core.config import get_settings
from golden_duckie.core.errors import (
    DatasetNotFoundError,
    GoldenDuckieError,
    InvalidInputError,
)
from golden_duckie.core.parse import CN_TZ, parse_bar_timestamp
from golden_duckie.core.types import DATE_PERIODS, Adjust, Period, SecID

_KLINE_DIR: str = "kline"
_TIMESTAMP_COLUMN: str = "timestamp"
_NAME_COLUMN: str = "name"
_VOLUME_COLUMN: str = "volume"
_VOLUME_LOTS_COLUMN: str = "volume_lots"
_AMOUNT_TEXT_COLUMN: str = "amount_text"
_DATASET_GLOB: str = "adjust=*/period=*/*.parquet"

_FLOAT_COLUMNS: tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "amplitude",
    "change_ratio",
    "change",
    "turnover_rate",
    "settlement",
)
_BASE_COLUMNS: tuple[str, ...] = (_TIMESTAMP_COLUMN, *_FLOAT_COLUMNS, _NAME_COLUMN)


def _get_path(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
) -> Path:
    """Return the Parquet path for one explicit secid."""
    return (
        get_settings().data_root()
        / _KLINE_DIR
        / f"adjust={Adjust(adjust).value}"
        / f"period={Period(period).value}"
        / f"{secid}.parquet"
    )


def _build_date_expr(dtype: pl.DataType, period: Period) -> pl.Expr:
    col = pl.col(_TIMESTAMP_COLUMN)
    if Period(period) in DATE_PERIODS:
        if dtype == pl.Date:
            return col.alias(_TIMESTAMP_COLUMN)
        if isinstance(dtype, pl.Datetime):
            return col.dt.date().alias(_TIMESTAMP_COLUMN)
        return col.cast(pl.Utf8).str.to_date("%Y-%m-%d", strict=True).alias(_TIMESTAMP_COLUMN)
    if isinstance(dtype, pl.Datetime):
        if dtype.time_zone is not None:
            raise ValueError("K-line intraday timestamps must be Beijing time")
        return col.cast(pl.Datetime("us")).alias(_TIMESTAMP_COLUMN)
    if dtype == pl.Date:
        return col.cast(pl.Datetime("us")).alias(_TIMESTAMP_COLUMN)
    return col.cast(pl.Utf8).str.to_datetime(strict=True).alias(_TIMESTAMP_COLUMN)


def _build_frame(
    rows: Iterable[Mapping[str, object]],
    period: Period,
    name: str,
) -> pl.DataFrame:
    frame = pl.DataFrame(list(rows))
    if _TIMESTAMP_COLUMN not in frame.columns:
        raise ValueError("K-line rows require a timestamp column")
    date_dtype = frame.schema[_TIMESTAMP_COLUMN]
    if _VOLUME_LOTS_COLUMN in frame.columns and _VOLUME_COLUMN not in frame.columns:
        frame = frame.rename({_VOLUME_LOTS_COLUMN: _VOLUME_COLUMN})
    columns: list[pl.Expr] = [pl.col(_TIMESTAMP_COLUMN)]
    for column in _FLOAT_COLUMNS:
        if column in frame.columns:
            columns.append(pl.col(column).cast(pl.Float64, strict=False).alias(column))
        else:
            columns.append(pl.lit(None, dtype=pl.Float64).alias(column))
    columns.append(pl.lit(name).alias(_NAME_COLUMN))
    try:
        built = (
            frame.lazy()
            .with_columns(_build_date_expr(date_dtype, period))
            .drop([column for column in (_AMOUNT_TEXT_COLUMN,) if column in frame.columns])
            .select(columns)
            .drop_nulls(_TIMESTAMP_COLUMN)
            .collect()
        )
    except pl.exceptions.ComputeError as exc:
        raise ValueError(
            "K-line timestamps must be plain ISO date/datetime without timezone offset; "
            "convert in sources to Beijing time"
        ) from exc
    built_date_dtype = built.schema[_TIMESTAMP_COLUMN]
    if Period(period) in DATE_PERIODS:
        if built_date_dtype != pl.Date:
            raise ValueError("K-line timestamp column must be pl.Date")
    elif not isinstance(built_date_dtype, pl.Datetime) or built_date_dtype.time_zone is not None:
        raise ValueError("K-line intraday timestamps must be Beijing time")
    return built


def _range_filter(lf: pl.LazyFrame, start_date: Date | None, end_date: Date | None) -> pl.LazyFrame:
    date_col = pl.col(_TIMESTAMP_COLUMN).cast(pl.Date)
    if start_date is not None:
        lf = lf.filter(date_col >= start_date)
    if end_date is not None:
        lf = lf.filter(date_col <= end_date)
    return lf


def store_bars(
    secid: SecID,
    rows: Iterable[Mapping[str, object]],
    *,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    name: str | None = None,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
) -> KlineStorageSummary:
    """Store K-line rows.

    Default (``overwrite=False``) upserts incoming bars by date and keeps all
    older rows. With ``overwrite=True``, existing rows inside ``[start_date,
    end_date]`` are removed first; omitting both dates replaces the whole entry.
    """
    period = Period(period)
    adjust = Adjust(adjust)
    path = _get_path(secid, period, adjust)
    existing: pl.DataFrame | None = pl.read_parquet(path) if path.exists() else None
    existing_rows = existing.height if existing is not None else 0
    existing_name = (
        existing[_NAME_COLUMN][0]
        if existing is not None and existing.height and _NAME_COLUMN in existing.columns
        else None
    )
    final_name = name or existing_name or ""
    incoming = _build_frame(rows, period, str(final_name))
    if incoming.height == 0:
        raise ValueError("no rows to store")

    if existing is None:
        combined = incoming.lazy()
    elif overwrite:
        if start_date is None and end_date is None:
            base = None
        else:
            date_col = pl.col(_TIMESTAMP_COLUMN).cast(pl.Date)
            keep = pl.lit(False)
            if start_date is not None:
                keep = keep | (date_col < start_date)
            if end_date is not None:
                keep = keep | (date_col > end_date)
            base = existing.lazy().filter(keep)
        combined = (
            pl.concat([base, incoming.lazy()], how="diagonal_relaxed")
            if base is not None
            else incoming.lazy()
        )
    else:
        combined = pl.concat([existing.lazy(), incoming.lazy()], how="diagonal_relaxed")

    combined = (
        combined.unique(subset=[_TIMESTAMP_COLUMN], keep="last")
        .sort(_TIMESTAMP_COLUMN)
        .select(_BASE_COLUMNS)
        .collect()
    )
    write_parquet_atomic(combined, path)
    first_raw = combined[_TIMESTAMP_COLUMN].min()
    last_raw = combined[_TIMESTAMP_COLUMN].max()
    return KlineStorageSummary(
        secid=secid,
        name=str(final_name),
        period=period,
        adjust=adjust,
        path=path,
        num_rows=combined.height,
        num_rows_added=combined.height - existing_rows,
        first_timestamp=parse_bar_timestamp(first_raw) if first_raw is not None else None,
        last_timestamp=parse_bar_timestamp(last_raw) if last_raw is not None else None,
    )


def load_frame(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> pl.DataFrame:
    """Load stored K-line rows, defaulting to the full date range."""
    path = _get_path(secid, period, adjust)
    if not path.exists():
        raise DatasetNotFoundError(
            f"no local data for {secid} ({Period(period).value}, {Adjust(adjust).value}) "
            f"at {path}; call sync_dataset / get_series first."
        )
    lf = _range_filter(pl.scan_parquet(path), start_date, end_date)
    return lf.sort(_TIMESTAMP_COLUMN).collect()


def _get_stats(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
) -> DatasetStats:
    """Return metadata for one stored dataset."""
    path = _get_path(secid, period, adjust)
    if not path.exists():
        raise DatasetNotFoundError(f"no local data at {path}; call get_series first")
    info = (
        pl.scan_parquet(path)
        .select(
            pl.len().alias("rows"),
            pl.col(_TIMESTAMP_COLUMN).min().alias("first_timestamp"),
            pl.col(_TIMESTAMP_COLUMN).max().alias("last_timestamp"),
            pl.col(_NAME_COLUMN).first().alias("name"),
        )
        .collect()
        .row(0, named=True)
    )
    first_raw = info["first_timestamp"]
    last_raw = info["last_timestamp"]
    stat = path.stat()
    return DatasetStats(
        secid=secid,
        name=info["name"] if int(info["rows"] or 0) else None,
        period=Period(period),
        adjust=Adjust(adjust),
        path=path,
        num_rows=int(info["rows"] or 0),
        first_timestamp=parse_bar_timestamp(first_raw) if first_raw is not None else None,
        last_timestamp=parse_bar_timestamp(last_raw) if last_raw is not None else None,
        size_kb=round(stat.st_size / 1024, 1),
        updated_at=DateTime.fromtimestamp(stat.st_mtime, tz=CN_TZ).replace(tzinfo=None),
    )


def list_dataset_stats() -> list[DatasetStats]:
    """List every stored K-line dataset with identifier and metadata."""
    base = get_settings().data_root() / _KLINE_DIR
    if not base.exists():
        return []
    datasets: list[DatasetStats] = []
    for path in sorted(base.glob(_DATASET_GLOB)):
        adjust_raw = path.parent.parent.name.split("=", 1)[-1]
        period_raw = path.parent.name.split("=", 1)[-1]
        try:
            info = _get_stats(parse_secid(path.stem), Period(period_raw), Adjust(adjust_raw))
        except OSError, ValueError, GoldenDuckieError:
            continue
        datasets.append(info)
    return datasets


def load_page(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    limit: int | None = None,
    offset: int = 0,
) -> tuple[pl.DataFrame, KlineStorageMetadata]:
    """Load a paged frame of stored K-line bars plus paging metadata."""
    if limit is not None:
        limit = check_limit(limit, MAX_NUM_LOAD_BARS)
    if offset < 0:
        raise InvalidInputError("offset must be >= 0")
    frame = load_frame(secid, period, adjust)
    total = frame.height
    end = max(0, total - offset)
    start = max(0, end - limit) if limit is not None else 0
    sliced = frame.slice(start, end - start)
    return sliced, KlineStorageMetadata(num_rows_total=total, offset=offset)


__all__ = [
    "list_dataset_stats",
    "load_frame",
    "load_page",
    "store_bars",
]
