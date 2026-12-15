"""Ledger store."""

import fcntl
import hashlib
import json
import os
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from datetime import date as Date
from pathlib import Path
from typing import Any

import polars as pl
from polars._typing import SchemaDict

from golden_duckie.core.errors import StorageError

from .codec import _iso_scalar, _now
from .common import _RECONCILIATION_SCHEMA, _SCHEMA_VERSION, _SNAPSHOT_SCHEMA, _TRANSACTION_SCHEMA


def _get_root(ledger_dir: Path | None = None) -> Path:
    """Return the ledger directory, defaulting to ``research/portfolio/ledger``."""
    if ledger_dir is not None:
        return ledger_dir.expanduser()
    return Path("research/portfolio/ledger")


def _transactions_path(root: Path) -> Path:
    return root / "transactions.parquet"


def _snapshots_path(root: Path) -> Path:
    return root / "snapshots.parquet"


def _reconciliations_path(root: Path) -> Path:
    return root / "reconciliations.parquet"


def _manifest_path(root: Path) -> Path:
    return root / "manifest.json"


@contextmanager
def _ledger_lock(root: Path) -> Generator[None]:
    """Serialize ledger writers with an advisory file lock."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".ledger.lock").open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _ensure_manifest_schema(root: Path) -> None:
    """Refuse writes when the manifest declares an unsupported or newer schema."""
    manifest_path = _manifest_path(root)
    if not manifest_path.exists():
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    version = manifest.get("schema_version")
    if version != _SCHEMA_VERSION:
        raise StorageError(
            f"ledger manifest schema_version {version!r} != supported {_SCHEMA_VERSION}",
            path=manifest_path,
        )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _empty_frame(schema: SchemaDict) -> pl.DataFrame:
    return pl.DataFrame(schema=schema)


def _read_table(path: Path, schema: SchemaDict) -> pl.DataFrame:
    if not path.exists():
        return _empty_frame(schema)
    frame = pl.scan_parquet(path).collect()
    if dict(frame.schema) != schema:
        raise StorageError(f"{path.name} schema mismatch: {frame.schema}", path=path)
    return frame


def _atomic_write_parquet(frame: pl.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent
    )
    os.close(lock_file_descriptor)
    temporary_path = Path(temporary_name)
    try:
        frame.write_parquet(temporary_path)
        temporary_path.replace(path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _atomic_write_text(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent
    )
    os.close(lock_file_descriptor)
    temporary_path = Path(temporary_name)
    try:
        temporary_path.write_text(text, encoding="utf-8")
        temporary_path.replace(path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _manifest_payload(root: Path) -> dict[str, Any]:
    tables: dict[str, Any] = {}
    for name, path, date_col in (
        ("transactions", _transactions_path(root), "date"),
        ("snapshots", _snapshots_path(root), "as_of"),
        ("reconciliations", _reconciliations_path(root), "as_of"),
    ):
        if not path.exists():
            continue
        frame = pl.scan_parquet(path)
        summary = (
            frame.select(
                pl.len().alias("rows"),
                pl.col(date_col).max().alias("latest_date"),
                pl.col("recorded_at").max().alias("latest_recorded_at"),
            )
            .collect()
            .row(0, named=True)
        )
        tables[name] = {
            "path": path.name,
            "rows": int(summary["rows"]),
            "sha256": _sha256(path),
            "latest_date": _iso_scalar(summary["latest_date"]),
            "latest_recorded_at": _iso_scalar(summary["latest_recorded_at"]),
        }
    return {
        "schema_version": _SCHEMA_VERSION,
        "updated_at": _now().isoformat(),
        "tables": tables,
    }


def _write_manifest(ledger_dir: Path | None = None) -> dict[str, Any]:
    """Rewrite ``manifest.json`` from the current Parquet files (locks)."""
    root = _get_root(ledger_dir)
    with _ledger_lock(root):
        return _write_manifest_locked(root)


def _write_manifest_locked(root: Path) -> dict[str, Any]:
    payload = _manifest_payload(root)
    _atomic_write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        _manifest_path(root),
    )
    return payload


def _read_transactions(
    ledger_dir: Path | None = None,
    start: Date | None = None,
    end: Date | None = None,
) -> pl.DataFrame:
    """Read transactions, optionally filtered by inclusive date range."""
    frame = _read_table(_transactions_path(_get_root(ledger_dir)), _TRANSACTION_SCHEMA)
    condition: pl.Expr | None = None
    if start is not None:
        condition = pl.col("date") >= start
    if end is not None:
        end_condition = pl.col("date") <= end
        condition = end_condition if condition is None else condition & end_condition
    lazy = frame.lazy()
    if condition is not None:
        lazy = lazy.filter(condition)
    return lazy.sort(["date", "recorded_at", "txn_id"]).collect()


def _read_reconciliations(
    ledger_dir: Path | None = None,
    start: Date | None = None,
    end: Date | None = None,
) -> pl.DataFrame:
    """Read manual App/broker reconciliation records."""
    frame = _read_table(_reconciliations_path(_get_root(ledger_dir)), _RECONCILIATION_SCHEMA)
    condition: pl.Expr | None = None
    if start is not None:
        condition = pl.col("as_of") >= start
    if end is not None:
        end_condition = pl.col("as_of") <= end
        condition = end_condition if condition is None else condition & end_condition
    lazy = frame.lazy()
    if condition is not None:
        lazy = lazy.filter(condition)
    return lazy.sort(["as_of", "recorded_at", "reconciliation_id"]).collect()


def _read_snapshots(
    ledger_dir: Path | None = None,
    as_of: Date | None = None,
) -> pl.DataFrame:
    """Read snapshot rows (latest snapshot for an as_of date when available)."""
    frame = _read_table(_snapshots_path(_get_root(ledger_dir)), _SNAPSHOT_SCHEMA)
    if not frame.height:
        return frame
    selected_lf = frame.lazy()
    if as_of is None:
        raw_as_of = selected_lf.select(pl.col("as_of").max()).collect().item()
        if isinstance(raw_as_of, Date):
            as_of = raw_as_of
    selected_lf = selected_lf.filter(pl.col("as_of") == as_of)
    latest_snapshot = (
        selected_lf.sort(["recorded_at", "snapshot_id"], descending=True)
        .head(1)
        .select("snapshot_id")
        .collect()
        .item()
    )
    if latest_snapshot is None:
        return _empty_frame(_SNAPSHOT_SCHEMA)
    return (
        selected_lf.filter(pl.col("snapshot_id") == latest_snapshot)
        .sort(["category", "bucket", "name"])
        .collect()
    )
