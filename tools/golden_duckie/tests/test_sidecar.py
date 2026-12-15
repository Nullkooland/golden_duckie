"""Unified storage sidecar envelope: schema, roundtrip and rejection."""

import json
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

from golden_duckie.astock_data.storage.sidecar import (
    SIDECAR_SCHEMA_VERSION,
    SidecarMeta,
    read_sidecar,
    write_sidecar,
)


def test_sidecar_roundtrip_unified_envelope(tmp_path: Path) -> None:
    path = tmp_path / "sample.parquet.meta.json"
    meta = SidecarMeta(
        dataset="financial_report",
        identifier="1.600941",
        name="中国移动",
        source="east_money",
        unit="CNY",
        num_rows=146,
        start_date=Date(1999, 12, 31),
        end_date=Date(2026, 9, 30),
        updated_at=DateTime.fromisoformat("2026-12-25T18:06:57.652642"),
        extra={"hits": 83, "snapshot_meta": {"has_more": False}},
    )
    write_sidecar(path, meta)

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert set(raw) == {
        "schema_version",
        "dataset",
        "identifier",
        "name",
        "source",
        "unit",
        "num_rows",
        "start_date",
        "end_date",
        "updated_at",
        "extra",
    }
    assert raw["schema_version"] == SIDECAR_SCHEMA_VERSION
    assert raw["dataset"] == "financial_report"
    assert raw["identifier"] == "1.600941"
    assert raw["start_date"] == "1999-12-31"
    assert raw["updated_at"] == "2026-12-25T18:06:57.652642"
    assert read_sidecar(path) == meta


def test_sidecar_rejects_legacy_or_corrupt_metadata(tmp_path: Path) -> None:
    legacy = tmp_path / "legacy.parquet.meta.json"
    legacy.write_text(
        json.dumps({"name": "中国移动", "source": "east_money"}),
        encoding="utf-8",
    )
    assert read_sidecar(legacy) is None

    corrupt = tmp_path / "corrupt.parquet.meta.json"
    corrupt.write_text("not-json", encoding="utf-8")
    assert read_sidecar(corrupt) is None

    missing = tmp_path / "missing.parquet.meta.json"
    assert read_sidecar(missing) is None
