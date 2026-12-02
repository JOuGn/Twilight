"""manifest 回读契约：手改过的清单必须在读入口就被拒。"""

from __future__ import annotations

import pytest
import yaml
from pydantic import ValidationError

from twilight.data.manifest import Manifest, PartitionRecord


def _record(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "dataset": "daily_bars_raw",
        "partition": "2024",
        "file": "daily_bars_raw/dt=2024/part-0.parquet",
        "rows": 10,
        "bytes": 2048,
        "checksum": "blake2b:" + "d" * 128,
        "source": "baostock",
        "schema_version": 1,
        "written_at": "2026-10-03T00:00:00+00:00",
        "issues": [],
    }
    base.update(overrides)
    return base


def _write_manifest(tmp_path, record: dict[str, object]) -> Manifest:
    manifest = Manifest(tmp_path / "manifest.yaml")
    payload = {"version": 1, "datasets": {"daily_bars_raw": {"2024": record}}}
    manifest.path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    return manifest


def test_valid_record_roundtrip(tmp_path) -> None:
    manifest = _write_manifest(tmp_path, _record())

    records = manifest.records()

    assert len(records) == 1
    assert records[0].checksum.startswith("blake2b:")
    assert records[0].issues == ()


def test_string_rows_rejected(tmp_path) -> None:
    manifest = _write_manifest(tmp_path, _record(rows="10"))

    with pytest.raises(ValidationError):
        manifest.records()


def test_unknown_field_rejected(tmp_path) -> None:
    manifest = _write_manifest(tmp_path, _record(notes="手工加注"))

    with pytest.raises(ValidationError):
        manifest.records()


def test_malformed_checksum_rejected(tmp_path) -> None:
    manifest = _write_manifest(tmp_path, _record(checksum="blake2b:deadbeef"))

    with pytest.raises(ValidationError):
        manifest.records()


def test_upsert_refuses_unreadable_record(tmp_path) -> None:
    manifest = Manifest(tmp_path / "manifest.yaml")
    bad = PartitionRecord(
        dataset="daily_bars_raw",
        partition="2024",
        file="daily_bars_raw/dt=2024/part-0.parquet",
        rows=10,
        bytes=2048,
        checksum="blake2b:deadbeef",
        source="unit",
        schema_version=1,
        written_at="2026-10-03T00:00:00+00:00",
    )

    with pytest.raises(ValidationError):
        manifest.upsert(bad)
