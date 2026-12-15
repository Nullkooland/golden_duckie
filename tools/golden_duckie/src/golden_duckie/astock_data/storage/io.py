"""Shared atomic write helpers for local data storage."""

import os
import uuid
from pathlib import Path

import polars as pl


def _temp_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")


def write_parquet_atomic(frame: pl.DataFrame, path: Path) -> None:
    """Write a Parquet frame atomically, replacing the destination on success."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _temp_path(path)
    try:
        frame.write_parquet(temp_path, compression="zstd")
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def write_text_atomic(path: Path, text: str) -> None:
    """Write UTF-8 text atomically, replacing the destination on success."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _temp_path(path)
    try:
        temp_path.write_text(text, encoding="utf-8")
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write raw bytes atomically, replacing the destination on success."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _temp_path(path)
    try:
        temp_path.write_bytes(data)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def write_ndjson_atomic(path: Path, rows: list[dict[str, object]]) -> None:
    """Write NDJSON rows atomically; an empty list writes an empty file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _temp_path(path)
    try:
        if rows:
            pl.DataFrame(rows, infer_schema_length=None).write_ndjson(temp_path)
        else:
            temp_path.write_text("", encoding="utf-8")
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


__all__ = [
    "write_bytes_atomic",
    "write_ndjson_atomic",
    "write_parquet_atomic",
    "write_text_atomic",
]
