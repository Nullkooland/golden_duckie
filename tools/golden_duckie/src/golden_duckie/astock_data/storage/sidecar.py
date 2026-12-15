"""Unified JSON metadata sidecar for local storage datasets.

Every cached data file (Parquet or NDJSON) may have an adjacent
``<filename>.meta.json`` with the same envelope schema. Dataset-specific
metadata belongs under ``extra`` instead of top-level keys.
"""

import json
from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

from golden_duckie.astock_data.storage.io import write_text_atomic
from golden_duckie.core.parse import parse_source_date, to_cn_time

SIDECAR_SCHEMA_VERSION = 3


@dataclass(frozen=True, slots=True)
class SidecarMeta:
    """Unified sidecar metadata envelope."""

    dataset: str
    identifier: str
    name: str | None = None
    source: str | None = None
    unit: str | None = None
    num_rows: int | None = None
    start_date: Date | None = None
    end_date: Date | None = None
    updated_at: DateTime | None = None
    extra: dict[str, object] = field(default_factory=dict)
    schema_version: int = SIDECAR_SCHEMA_VERSION


def _payload(meta: SidecarMeta) -> dict[str, object]:
    updated = to_cn_time(meta.updated_at).isoformat() if meta.updated_at is not None else None
    return {
        "schema_version": SIDECAR_SCHEMA_VERSION,
        "dataset": meta.dataset,
        "identifier": meta.identifier,
        "name": meta.name,
        "source": meta.source,
        "unit": meta.unit,
        "num_rows": meta.num_rows,
        "start_date": meta.start_date.isoformat() if meta.start_date is not None else None,
        "end_date": meta.end_date.isoformat() if meta.end_date is not None else None,
        "updated_at": updated,
        "extra": meta.extra,
    }


def write_sidecar(meta_path: Path, meta: SidecarMeta) -> None:
    """Write the unified metadata sidecar atomically."""
    write_text_atomic(
        meta_path,
        json.dumps(_payload(meta), ensure_ascii=False, separators=(",", ":")),
    )


def _parse_datetime(value: object) -> DateTime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = DateTime.fromisoformat(value)
    except ValueError:
        return None
    return to_cn_time(parsed)


def read_sidecar(meta_path: Path) -> SidecarMeta | None:
    """Read a unified metadata sidecar; missing/corrupt/old versions return None."""
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    if raw.get("schema_version") != SIDECAR_SCHEMA_VERSION:
        return None
    dataset = raw.get("dataset")
    identifier = raw.get("identifier")
    if not isinstance(dataset, str) or not isinstance(identifier, str):
        return None
    raw_extra = raw.get("extra")
    extra = raw_extra if isinstance(raw_extra, dict) else {}
    rows_raw = raw.get("num_rows")
    start_raw = raw.get("start_date")
    end_raw = raw.get("end_date")
    return SidecarMeta(
        dataset=dataset,
        identifier=identifier,
        name=raw.get("name") if isinstance(raw.get("name"), str) else None,
        source=raw.get("source") if isinstance(raw.get("source"), str) else None,
        unit=raw.get("unit") if isinstance(raw.get("unit"), str) else None,
        num_rows=rows_raw if isinstance(rows_raw, int) else None,
        start_date=parse_source_date(start_raw) if isinstance(start_raw, str) else None,
        end_date=parse_source_date(end_raw) if isinstance(end_raw, str) else None,
        updated_at=_parse_datetime(raw.get("updated_at")),
        extra=dict(extra),
    )


__all__ = [
    "SIDECAR_SCHEMA_VERSION",
    "SidecarMeta",
    "read_sidecar",
    "write_sidecar",
]
