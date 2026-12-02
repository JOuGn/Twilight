"""PartitionStore 写入协议与 verify 对账的验收测试。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

import twilight.data.store as store_module
from twilight.data.manifest import Manifest, PartitionRecord
from twilight.data.store import PART_FILE_NAME, TMP_SUFFIX, PartitionStore


@pytest.fixture
def store(tmp_path: Path) -> PartitionStore:
    return PartitionStore(tmp_path / "market")


def _shift_year(df: pl.DataFrame, years: int) -> pl.DataFrame:
    return df.with_columns(
        pl.date(
            pl.col("date").dt.year() + years,
            pl.col("date").dt.month(),
            pl.col("date").dt.day(),
        ).alias("date")
    )


def _sorted(df: pl.DataFrame) -> pl.DataFrame:
    return df.sort(["symbol", "date"])


# ─── ① 写读往返一致 ─────────────────────────────────────────────────────────


def test_write_then_scan_roundtrip(store: PartitionStore, sample_price_df: pl.DataFrame) -> None:
    record = store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")

    assert record.rows == sample_price_df.height
    got = store.scan("daily_bars_raw").collect()
    assert got.height == record.rows
    assert got.select(sample_price_df.columns).sort(sample_price_df.columns).equals(
        _sorted(sample_price_df)
    )
    assert "dt" in got.columns  # 分区值由目录名推出，不重复存进文件
    assert got.schema["dt"] == pl.Utf8  # 与 manifest 分区键、DuckDB 视图同为字符串


def test_scan_filters_by_year(store: PartitionStore, sample_price_df: pl.DataFrame) -> None:
    store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    store.write_partition("daily_bars_raw", "2023", _shift_year(sample_price_df, -1), source="unit")

    assert store.scan("daily_bars_raw").collect().height == 20
    assert store.scan("daily_bars_raw", end_year=2023).collect().height == 10
    assert store.scan("daily_bars_raw", start_year=2024).collect().height == 10
    with pytest.raises(FileNotFoundError):
        store.scan("daily_bars_raw", start_year=2025, end_year=2026)


def test_rejects_empty_partition(store: PartitionStore, sample_price_df: pl.DataFrame) -> None:
    with pytest.raises(ValueError, match="空分区"):
        store.write_partition("daily_bars_raw", "2024", sample_price_df.clear(), source="unit")


# ─── ② 写入被中断：旧分区完好，manifest 未被污染 ─────────────────────────────


def test_interrupted_write_keeps_old_partition_and_manifest(
    store: PartitionStore, sample_price_df: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    final_path = store.market_root / first.file
    original = final_path.read_bytes()

    def boom(_path: Path) -> str:
        raise OSError("模拟写入中断")

    monkeypatch.setattr(store_module, "checksum_file", boom)

    changed = sample_price_df.with_columns((pl.col("close") * 2).alias("close"))
    with pytest.raises(OSError, match="模拟写入中断"):
        store.write_partition("daily_bars_raw", "2024", changed, source="unit")

    monkeypatch.undo()  # 桩只用于 write_partition，后面的 verify 要走真实实现
    assert final_path.read_bytes() == original
    assert store.manifest.records("daily_bars_raw") == [first]
    assert not list(store.partition_dir("daily_bars_raw", "2024").glob(f"*{TMP_SUFFIX}"))
    assert store.verify("daily_bars_raw") == []


def test_leftover_tmp_from_kill_is_reported_but_not_read(
    store: PartitionStore, sample_price_df: pl.DataFrame
) -> None:
    store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    stale = store.partition_dir("daily_bars_raw", "2024") / f"{PART_FILE_NAME}{TMP_SUFFIX}"
    stale.write_bytes(b"half-written")

    problems = store.verify("daily_bars_raw")
    assert [p.detail for p in problems] == [f"残留临时文件未清理: {stale.name}"]
    assert store.scan("daily_bars_raw").collect().height == 10


# ─── ③ 篡改与截断必须被 verify 定位 ─────────────────────────────────────────


def test_tampered_content_detected_by_checksum(
    store: PartitionStore, sample_price_df: pl.DataFrame
) -> None:
    record = store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    path = store.market_root / record.file

    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF  # 只改内容，保留 footer 魔数与文件大小
    path.write_bytes(bytes(data))

    problems = store.verify("daily_bars_raw")
    assert len(problems) == 1
    assert problems[0].dataset == "daily_bars_raw"
    assert problems[0].partition == "2024"
    assert "校验和不符" in problems[0].detail


def test_truncated_file_detected_by_magic(
    store: PartitionStore, sample_price_df: pl.DataFrame
) -> None:
    record = store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    path = store.market_root / record.file
    path.write_bytes(path.read_bytes()[:-8])

    details = " | ".join(p.detail for p in store.verify("daily_bars_raw"))
    assert "魔数不符" in details
    assert "字节数不符" in details


def test_missing_partition_file_detected(
    store: PartitionStore, sample_price_df: pl.DataFrame
) -> None:
    record = store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    (store.market_root / record.file).unlink()

    problems = store.verify("daily_bars_raw")
    assert [str(p) for p in problems] == ["[daily_bars_raw/2024] 分区文件缺失"]


def test_unregistered_partition_detected(
    store: PartitionStore, sample_price_df: pl.DataFrame
) -> None:
    store.write_partition("daily_bars_raw", "2024", sample_price_df, source="unit")
    stray = store.partition_dir("daily_bars_raw", "2025")
    stray.mkdir(parents=True)
    (stray / PART_FILE_NAME).write_bytes(b"junk")

    problems = store.verify()
    assert any(p.partition == "2025" and "未登记" in p.detail for p in problems)


def test_written_at_uses_utc_and_dates_survive_roundtrip(
    store: PartitionStore,
) -> None:
    df = pl.DataFrame(
        {
            "symbol": ["SH600000"],
            "date": [date(2000, 1, 4)],
            "close": [12.34],
        }
    )
    record = store.write_partition("daily_bars_raw", "2000", df, source="unit")

    assert record.written_at.endswith("+00:00")
    got = store.scan("daily_bars_raw").collect()
    assert got["date"].to_list() == [date(2000, 1, 4)]


def test_manifest_roundtrip_preserves_record(tmp_path: Path) -> None:
    manifest = Manifest(tmp_path / "_meta" / "manifest.yaml")
    record = PartitionRecord(
        dataset="daily_bars_raw",
        partition="2024",
        file="daily_bars_raw/dt=2024/part-0.parquet",
        rows=10,
        bytes=2048,
        checksum="blake2b:" + "d" * 128,  # 回落读模型会校验摘要格式，不能用假短串
        source="baostock",
        schema_version=1,
        written_at="2026-10-03T00:00:00+00:00",
        issues=("1 行 OHLC 异常",),
    )

    manifest.upsert(record)
    assert manifest.records() == [record]
    assert manifest.records("other_dataset") == []
    assert manifest.drop("daily_bars_raw", "2024") is True
    assert manifest.records() == []
