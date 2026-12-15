"""Per-stock financial snapshot storage (NDJSON + metadata sidecar).

Layout: ``<data_root>/stock/<secid>/financials/<dataset>.ndjson`` plus
``<dataset>.ndjson.meta.json``. One canonical file stores the maximum number
of periods; callers request a window (e.g. latest 12 periods) through a lazy
Polars ``scan_ndjson`` pipeline instead of creating one file per ``periods``
value.

Management API:
- ``list_snapshots(secid=None)``: index entries with dataset, source,
  updated_at, row count and date range metadata.
- ``load_snapshot(..., periods=None, start_date=None, end_date=None)``:
  load the canonical snapshot, optionally taking the latest N reporting
  periods and/or a report-date range.
- ``store_snapshot(..., start_date=None, end_date=None, overwrite=False)``:
  merge by fiscal period, cap to ``MAX_NUM_FINANCIAL_PERIODS`` latest rows per
  section, and rewrite the NDJSON snapshot atomically.
"""

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path
from typing import Any

import polars as pl
from pydantic import TypeAdapter, ValidationError

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.limits import MAX_NUM_FINANCIAL_PERIODS
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    BalanceSheetRow,
    CashflowStatementRow,
    FinancialIndicatorRow,
    FinancialIndicators,
    FinancialReport,
    FinancialRow,
    FinancialSnapshot,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.astock_data.storage.io import (
    write_ndjson_atomic,
)
from golden_duckie.astock_data.storage.sidecar import (
    SidecarMeta,
    read_sidecar,
    write_sidecar,
)
from golden_duckie.astock_data.storage.stock.models import StockDataEntry, StockDataset
from golden_duckie.core.config import get_settings
from golden_duckie.core.parse import CN_TZ, get_now_cn, parse_source_date
from golden_duckie.core.serialize import serialize_payload
from golden_duckie.core.types import SecID

log = logging.getLogger(__name__)

_SECTION_FIELDS: dict[StockDataset, tuple[str, ...]] = {
    StockDataset.FINANCIAL_REPORT: ("summary", "income", "balance", "cashflow"),
    StockDataset.BALANCE_DETAIL: ("rows",),
    StockDataset.FINANCIAL_INDICATORS: ("rows",),
}
type _RowKey = tuple[int, int] | tuple[str, str]

_ROW_MODELS: dict[StockDataset, dict[str, type[FinancialRow]]] = {
    StockDataset.FINANCIAL_REPORT: {
        "summary": FinancialSummaryRow,
        "income": IncomeStatementRow,
        "balance": BalanceSheetRow,
        "cashflow": CashflowStatementRow,
    },
    StockDataset.BALANCE_DETAIL: {"rows": BalanceSheetDetailRow},
    StockDataset.FINANCIAL_INDICATORS: {"rows": FinancialIndicatorRow},
}


def _stock_root() -> Path:
    return get_settings().data_root() / "stock"


def _secid_financials_dir(secid: SecID) -> Path:
    return _stock_root() / str(secid) / "financials"


def _snapshot_path(secid: SecID, dataset: StockDataset) -> Path:
    return _secid_financials_dir(secid) / f"{dataset.value}.ndjson"


def _meta_path(data_path: Path) -> Path:
    return data_path.with_name(f"{data_path.name}.meta.json")


def _quarter_end(period: FiscalQuarter) -> Date:
    month_day = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}[period.quarter]
    return Date(period.year, month_day[0], month_day[1])


def _row_rows[RowT: FinancialRow](rows: Sequence[RowT]) -> list[FinancialRow]:
    return list(rows)


def _row_date(row: FinancialRow) -> Date | None:
    if row.report_date is not None:
        return row.report_date
    if row.period is not None:
        return _quarter_end(row.period)
    return None


def _row_key(row: FinancialRow) -> _RowKey | None:
    if row.period is not None:
        return (row.period.year, row.period.quarter)
    if row.report_date is not None:
        return ("date", row.report_date.isoformat())
    return None


def _section_lists(result: FinancialSnapshot) -> list[tuple[str, list[FinancialRow]]]:
    if isinstance(result, FinancialReport):
        return [
            ("summary", _row_rows(result.summary)),
            ("income", _row_rows(result.income)),
            ("balance", _row_rows(result.balance)),
            ("cashflow", _row_rows(result.cashflow)),
        ]
    if isinstance(result, BalanceDetail):
        return [("rows", _row_rows(result.rows))]
    if isinstance(result, FinancialIndicators):
        return [("rows", _row_rows(result.rows))]
    raise TypeError(f"unsupported stock financial model: {type(result).__name__}")


def _typed_rows[RowT: FinancialRow](
    rows: Sequence[FinancialRow],
    model: type[RowT],
) -> list[RowT]:
    """Validate that one section contains only its intended row type."""
    typed: list[RowT] = []
    for row in rows:
        if not isinstance(row, model):
            raise TypeError(
                f"financial section expected {model.__name__}, got {type(row).__name__}"
            )
        typed.append(row)
    return typed


def _with_sections(
    result: FinancialSnapshot,
    entries: dict[str, list[FinancialRow]],
) -> FinancialSnapshot:
    if isinstance(result, FinancialReport):
        summary = _typed_rows(entries["summary"], FinancialSummaryRow)
        income = _typed_rows(entries["income"], IncomeStatementRow)
        balance = _typed_rows(entries["balance"], BalanceSheetRow)
        cashflow = _typed_rows(entries["cashflow"], CashflowStatementRow)
        return replace(
            result,
            summary=summary,
            income=income,
            balance=balance,
            cashflow=cashflow,
            num_rows=len(summary) + len(income) + len(balance) + len(cashflow),
        )
    if isinstance(result, BalanceDetail):
        rows = _typed_rows(entries["rows"], BalanceSheetDetailRow)
        return replace(result, rows=rows, num_rows=len(rows))
    if isinstance(result, FinancialIndicators):
        rows = _typed_rows(entries["rows"], FinancialIndicatorRow)
        return replace(result, rows=rows, num_rows=len(rows))
    raise TypeError(f"unsupported stock financial model: {type(result).__name__}")


def _in_range(value: Date | None, start_date: Date | None, end_date: Date | None) -> bool:
    if value is None:
        return False
    if start_date is not None and value < start_date:
        return False
    return end_date is None or value <= end_date


def _cap_financial(result: FinancialSnapshot, max_num_periods: int) -> FinancialSnapshot:
    entries = {
        field: sorted(rows, key=lambda row: _row_date(row) or Date.min, reverse=True)[
            :max_num_periods
        ]
        for field, rows in _section_lists(result)
    }
    return _with_sections(result, entries)


def _merge_financial(
    existing: FinancialSnapshot,
    incoming: FinancialSnapshot,
    *,
    overwrite: bool,
    start_date: Date | None,
    end_date: Date | None,
) -> FinancialSnapshot:
    if type(existing) is not type(incoming):
        return incoming
    large_range = start_date is None and end_date is None
    incoming_entries = dict(_section_lists(incoming))
    entries: dict[str, list[FinancialRow]] = {}
    for field, old_rows in _section_lists(existing):
        new_rows = incoming_entries.get(field, [])
        kept: list[FinancialRow] = []
        for row in old_rows:
            if overwrite and (large_range or _in_range(_row_date(row), start_date, end_date)):
                continue
            kept.append(row)
        merged_by_key: dict[_RowKey, FinancialRow] = {}
        unkeyed: list[FinancialRow] = []
        for row in kept:
            key = _row_key(row)
            if key is None:
                unkeyed.append(row)
            else:
                merged_by_key[key] = row
        for row in new_rows:
            key = _row_key(row)
            if key is None:
                unkeyed.append(row)
            else:
                merged_by_key[key] = row
        rows = [*merged_by_key.values(), *unkeyed]
        rows.sort(key=lambda row: _row_date(row) or Date.min, reverse=True)
        entries[field] = rows[:MAX_NUM_FINANCIAL_PERIODS]
    return _with_sections(incoming, entries)


@dataclass(frozen=True, slots=True)
class _StoredFinancialSnapshot[T]:
    """Loaded stock financial snapshot plus its unified storage index entry."""

    entry: StockDataEntry
    result: T


def _serialized_row_date(dataset: StockDataset, row: dict[str, object]) -> str:
    report_date = row.get("report_date")
    if isinstance(report_date, str):
        parsed = parse_source_date(report_date)
        if parsed is not None:
            return parsed.isoformat()
    period = row.get("period")
    if isinstance(period, dict):
        year = period.get("year")
        quarter = period.get("quarter")
        if isinstance(year, int) and isinstance(quarter, int):
            return _quarter_end(FiscalQuarter(year, quarter)).isoformat()
    return ""


def _flatten_rows(dataset: StockDataset, payload: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for section in _SECTION_FIELDS[dataset]:
        section_rows = payload.get(section)
        if not isinstance(section_rows, list):
            continue
        for row in section_rows:
            if not isinstance(row, dict):
                continue
            flat: dict[str, object] = {k: v for k, v in row.items() if k != "period"}
            period = row.get("period")
            if (
                isinstance(period, dict)
                and isinstance(period.get("year"), int)
                and isinstance(period.get("quarter"), int)
            ):
                flat["period_year"] = period["year"]
                flat["period_quarter"] = period["quarter"]
            else:
                flat["period_year"] = None
                flat["period_quarter"] = None
            flat["_section"] = section
            flat["_row_date"] = _serialized_row_date(dataset, row)
            rows.append(flat)
    return rows


def _read_meta(path: Path) -> SidecarMeta | None:
    meta = read_sidecar(_meta_path(path))
    if meta is None:
        return None
    return meta


def _entry_from_meta(path: Path, meta: SidecarMeta) -> StockDataEntry | None:
    if not path.exists():
        return None
    try:
        secid = parse_secid(meta.identifier)
        dataset = StockDataset(meta.dataset)
    except ValueError:
        return None
    if dataset not in _SECTION_FIELDS:
        return None
    raw_snapshot_meta = meta.extra.get("snapshot_meta")
    snapshot_meta = raw_snapshot_meta if isinstance(raw_snapshot_meta, dict) else {}
    rows_raw = meta.num_rows if meta.num_rows is not None else snapshot_meta.get("count")
    name_raw = meta.name if meta.name is not None else snapshot_meta.get("name")
    stat = path.stat()
    updated_at = meta.updated_at or DateTime.fromtimestamp(stat.st_mtime, tz=CN_TZ).replace(
        tzinfo=None
    )
    return StockDataEntry(
        identifier=f"{secid}:{dataset.value}",
        secid=secid,
        dataset=dataset,
        params={},
        updated_at=updated_at,
        source=meta.source,
        start_date=meta.start_date,
        end_date=meta.end_date,
        num_rows=rows_raw if isinstance(rows_raw, int) else None,
        path=path,
        size_kb=round(stat.st_size / 1024, 1),
        name=name_raw if isinstance(name_raw, str) else None,
    )


def _scan_rows(
    path: Path,
    *,
    periods: int | None,
    start_date: Date | None,
    end_date: Date | None,
) -> pl.DataFrame:
    if not path.exists():
        raise FileNotFoundError(path)
    if path.stat().st_size == 0:
        return pl.DataFrame()
    lf = pl.scan_ndjson(path, infer_schema_length=None).with_columns(
        pl.len().over("_section").alias("_section_total"),
        pl.col("_row_date").rank("ordinal", descending=True).over("_section").alias("_rank"),
    )
    if periods is not None:
        lf = lf.filter(pl.col("_rank") <= periods)
    if start_date is not None or end_date is not None:
        lf = lf.filter(pl.col("_row_date").is_not_null() & (pl.col("_row_date") != ""))
        if start_date is not None:
            lf = lf.filter(pl.col("_row_date") >= start_date.isoformat())
        if end_date is not None:
            lf = lf.filter(pl.col("_row_date") <= end_date.isoformat())
    return lf.sort(["_section", "_row_date"], descending=[False, True]).collect()


def _payload_for_window(
    dataset: StockDataset,
    meta: SidecarMeta,
    frame: pl.DataFrame,
    periods: int | None,
) -> dict[str, Any]:
    raw_snapshot_meta = meta.extra.get("snapshot_meta")
    if not isinstance(raw_snapshot_meta, dict):
        raise ValueError("snapshot meta missing snapshot_meta")
    snapshot_meta = raw_snapshot_meta
    sections = _SECTION_FIELDS[dataset]
    grouped: dict[str, list[dict[str, object]]] = {section: [] for section in sections}
    row_models = _ROW_MODELS[dataset]
    section_total = 0
    for raw_row in frame.to_dicts() if frame.height else []:
        row: dict[str, Any] = dict(raw_row)
        total_raw = row.pop("_section_total", None)
        if isinstance(total_raw, int):
            section_total = max(section_total, total_raw)
        row.pop("_rank", None)
        section = row.pop("_section", None)
        row_date = row.pop("_row_date", None)
        year = row.pop("period_year", None)
        quarter = row.pop("period_quarter", None)
        if not isinstance(section, str) or section not in grouped:
            continue
        model = row_models[section]
        allowed = {field.name for field in fields(model)}
        period = (
            {"year": int(year), "quarter": int(quarter)}
            if year is not None and quarter is not None
            else None
        )
        record = {name: row.get(name) for name in allowed if name != "period"}
        record["period"] = period
        del row_date
        grouped[section].append(record)
    payload: dict[str, Any] = dict(snapshot_meta)
    for section in sections:
        payload[section] = grouped[section]
    payload["num_rows"] = sum(len(rows) for rows in grouped.values())
    has_more = bool(snapshot_meta.get("has_more"))
    if periods is not None and section_total > periods:
        has_more = True
    payload["has_more"] = has_more
    return payload


def _load_snapshot_from_storage[T](
    path: Path,
    meta: SidecarMeta,
    dataset: StockDataset,
    model_type: type[T],
) -> T | None:
    try:
        frame = _scan_rows(path, periods=None, start_date=None, end_date=None)
        payload = _payload_for_window(dataset, meta, frame, periods=None)
        return TypeAdapter(model_type).validate_json(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
    except (OSError, TypeError, ValueError, ValidationError, pl.exceptions.ComputeError) as exc:
        log.warning("financial snapshot storage unreadable (%s): %s", path, exc)
        return None


def list_snapshots(secid: SecID | None = None) -> list[StockDataEntry]:
    """List per-stock financial snapshot entries with unified metadata."""
    if secid is not None:
        roots = [_secid_financials_dir(secid)]
    else:
        base = _stock_root()
        roots = list(base.glob("*/financials")) if base.exists() else []
    entries: list[StockDataEntry] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.glob("*.ndjson")):
            meta = _read_meta(path)
            if meta is None:
                continue
            entry = _entry_from_meta(path, meta)
            if entry is not None and (secid is None or entry.secid == secid):
                entries.append(entry)
    return entries


def load_snapshot[T](
    secid: SecID,
    dataset: StockDataset,
    model_type: type[T],
    *,
    periods: int | None = None,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> _StoredFinancialSnapshot[T] | None:
    """Load canonical NDJSON snapshot, optionally windowed to latest periods/date range."""
    dataset_enum = dataset
    if dataset_enum not in _SECTION_FIELDS:
        return None
    path = _snapshot_path(secid, dataset_enum)
    meta = _read_meta(path)
    if meta is None:
        return None
    if meta.dataset != dataset_enum.value or meta.identifier != str(secid):
        return None
    entry = _entry_from_meta(path, meta)
    if entry is None:
        return None
    try:
        frame = _scan_rows(path, periods=periods, start_date=start_date, end_date=end_date)
        payload = _payload_for_window(dataset_enum, meta, frame, periods)
        result = TypeAdapter(model_type).validate_json(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
    except (OSError, TypeError, ValueError, ValidationError, pl.exceptions.ComputeError) as exc:
        log.warning("financial snapshot storage unreadable (%s): %s", path, exc)
        return None
    return _StoredFinancialSnapshot(entry, result)


def store_snapshot(
    secid: SecID,
    dataset: StockDataset,
    result: FinancialSnapshot,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
    overwrite: bool = False,
) -> StockDataEntry:
    """Store/merge a financial snapshot in canonical NDJSON and return its index entry."""
    dataset_enum = dataset
    if dataset_enum not in _SECTION_FIELDS:
        raise ValueError(f"unsupported financial snapshot dataset: {dataset_enum.value}")
    path = _snapshot_path(secid, dataset_enum)
    merged: FinancialSnapshot = result
    if path.exists() and not (overwrite and start_date is None and end_date is None):
        existing_meta = _read_meta(path)
        if existing_meta is not None:
            existing = _load_snapshot_from_storage(
                path,
                existing_meta,
                dataset_enum,
                type(result),
            )
            if existing is not None:
                merged = _merge_financial(
                    existing,
                    result,
                    overwrite=overwrite,
                    start_date=start_date,
                    end_date=end_date,
                )
    merged = _cap_financial(merged, MAX_NUM_FINANCIAL_PERIODS)
    payload = json.loads(serialize_payload(merged))
    if not isinstance(payload, dict):
        raise TypeError("financial snapshot payload must be an object")
    flat_rows = _flatten_rows(dataset_enum, payload)
    parsed_dates = sorted(
        parsed
        for row in flat_rows
        if isinstance((row_date := row.get("_row_date")), str)
        and row_date
        and (parsed := parse_source_date(row_date)) is not None
    )
    source_raw = getattr(merged, "source", None)
    now = get_now_cn()
    snapshot_meta = {
        key: value for key, value in payload.items() if key not in _SECTION_FIELDS[dataset_enum]
    }
    name_raw = snapshot_meta.get("name")
    unit_raw = snapshot_meta.get("unit")
    meta = SidecarMeta(
        dataset=dataset_enum.value,
        identifier=str(secid),
        name=name_raw if isinstance(name_raw, str) else None,
        source=source_raw if isinstance(source_raw, str) else None,
        unit=unit_raw if isinstance(unit_raw, str) else None,
        num_rows=len(flat_rows),
        start_date=parsed_dates[0] if parsed_dates else None,
        end_date=parsed_dates[-1] if parsed_dates else None,
        updated_at=now,
        extra={"snapshot_meta": snapshot_meta},
    )
    try:
        write_ndjson_atomic(path, flat_rows)
        write_sidecar(_meta_path(path), meta)
    except (OSError, TypeError, ValueError) as exc:
        log.warning("financial snapshot storage write failed (%s): %s", path, exc)
    entry = _entry_from_meta(path, meta)
    if entry is None:
        raise ValueError(f"failed to build financial snapshot entry for {secid}")
    return entry


__all__ = [
    "list_snapshots",
    "load_snapshot",
    "store_snapshot",
]
