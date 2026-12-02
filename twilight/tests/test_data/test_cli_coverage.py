"""`data coverage` / `data plan` 命令层测试：只读本地分区、不联网、被额度拦下要非零退出。

这两条命令是"发请求之前先确认方案"的入口，所以它们的输出必须能直接回答
「缺多少行、从哪个源、要几次、额度够不够」，而不是给一张原始表让人自己算。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from twilight.config import DataConfig, Settings
from twilight.data.backfill import RAW_DATASET
from twilight.data.canonical import IFIND_RAW_DATASET
from twilight.data.sources.base import BARS_COLUMNS
from twilight.data.store import PartitionStore
from twilight.main import app

runner = CliRunner()

D1 = date(2026, 11, 3)
D2 = date(2026, 11, 4)


def bars(rows: list[dict[str, object]]) -> pl.DataFrame:
    schema = {
        "symbol": pl.Utf8,
        "date": pl.Date,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "preclose": pl.Float64,
        "volume": pl.Float64,
        "amount": pl.Float64,
        "turn": pl.Float64,
        "tradestatus": pl.Int64,
        "pct_chg": pl.Float64,
        "is_st": pl.Int64,
    }
    filled = [{**dict.fromkeys(BARS_COLUMNS), **r} for r in rows]
    return pl.DataFrame(filled, schema=schema).select(BARS_COLUMNS)


@pytest.fixture
def market(tmp_path, monkeypatch: pytest.MonkeyPatch) -> PartitionStore:
    monkeypatch.setattr(
        "twilight.config.get_settings",
        lambda: Settings(data=DataConfig(data_dir=tmp_path / "data")),
    )
    return PartitionStore(tmp_path / "data" / "market")


def symbols_file(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def flat(text: str) -> str:
    """rich 在非终端下按 80 列软换行，断言前先摊平空白。"""
    return " ".join(text.split())


def ohlc(close: float) -> dict[str, float]:
    return {"open": close - 0.1, "high": close + 0.1, "low": close - 0.2, "close": close}


# ─── coverage ────────────────────────────────────────────────────────────────


def test_coverage_lists_each_source_dataset(market: PartitionStore) -> None:
    market.write_partition(
        RAW_DATASET,
        "2026",
        bars([
            {"symbol": "SH600000", "date": D1, **ohlc(10.0), "tradestatus": 1, "is_st": 0},
            {"symbol": "SH600000", "date": D2, **ohlc(10.1), "tradestatus": 1, "is_st": 0},
        ]),
        source="baostock",
    )
    market.write_partition(
        IFIND_RAW_DATASET,
        "2026",
        bars([{"symbol": "BJ920799", "date": D2, **ohlc(27.4)}]),
        source="ifind",
    )
    result = runner.invoke(app, ["data", "coverage", "--start", D1.isoformat()])
    assert result.exit_code == 0, result.output
    text = flat(result.output)
    assert "daily_bars_raw" in text
    assert "daily_bars_ifind_raw" in text
    assert "rows= 2" in text
    assert "BJ920799" not in text  # 概况级输出，不逐票列名


def test_coverage_counts_only_anchor_complete_rows(market: PartitionStore) -> None:
    """只有收盘价的占位行不算有效行 —— 与覆盖度引擎同一口径。"""
    market.write_partition(
        IFIND_RAW_DATASET,
        "2026",
        bars([
            {"symbol": "SH600000", "date": D1, **ohlc(10.0)},
            {"symbol": "SH600000", "date": D2, "close": 10.1},
        ]),
        source="ifind",
    )
    result = runner.invoke(
        app, ["data", "coverage", "--start", D1.isoformat(), "--dataset", IFIND_RAW_DATASET]
    )
    assert result.exit_code == 0, result.output
    assert "rows= 1" in flat(result.output)


def test_coverage_rejects_unknown_dataset(market: PartitionStore) -> None:
    result = runner.invoke(app, ["data", "coverage", "--dataset", "no_such_dataset"])
    assert result.exit_code == 1
    assert "没有匹配的数据集" in result.output


# ─── plan ────────────────────────────────────────────────────────────────────


def test_plan_derives_calendar_from_disk_and_lists_gaps(
    market: PartitionStore, tmp_path: Path
) -> None:
    market.write_partition(
        RAW_DATASET,
        "2026",
        bars([
            {"symbol": "SH600000", "date": D1, **ohlc(10.0), "tradestatus": 1, "is_st": 0},
            {"symbol": "SH600000", "date": D2, **ohlc(10.1), "tradestatus": 1, "is_st": 0},
        ]),
        source="baostock",
    )
    syms = symbols_file(tmp_path / "symbols.txt", ["SH600000", "SZ000001"])
    result = runner.invoke(
        app,
        [
            "data", "plan",
            "--start", D1.isoformat(),
            "--end", D2.isoformat(),
            "--symbols", str(syms),
        ],
    )
    assert result.exit_code == 0, result.output
    text = flat(result.output)
    assert "未发任何请求" in text
    assert "2 个交易日" in text
    # iFinD 自己的 raw 是空的 → 4 行全缺；baostock 已覆盖 SH600000 两天 → 只缺 2 行
    assert "daily_bars_ifind_raw: 缺 4 行" in text
    assert "daily_bars_raw: 缺 2 行" in text
    assert "tradestatus,is_st" in text


def test_plan_without_any_calendar_refuses_to_conclude(
    market: PartitionStore, tmp_path: Path
) -> None:
    """空盘上"零缺口"是假结论，必须报出来并给下一步。"""
    syms = symbols_file(tmp_path / "symbols.txt", ["SH600000"])
    result = runner.invoke(
        app,
        [
            "data", "plan",
            "--start", D1.isoformat(),
            "--end", D2.isoformat(),
            "--symbols", str(syms),
        ],
    )
    assert result.exit_code == 1
    assert "没有任何交易日" in flat(result.output)
    assert "data backfill" in flat(result.output)


def test_plan_is_blocked_by_the_ifind_monthly_quota(
    market: PartitionStore, tmp_path: Path
) -> None:
    """270 只北交所 × 28 天 = 7560 行 → 76 次 > 5 次/月，必须在发请求之前拦下。"""
    days = [date(2026, 1, 1 + d) for d in range(28)]
    calendar = symbols_file(tmp_path / "calendar.txt", [d.isoformat() for d in days])
    universe = symbols_file(tmp_path / "symbols.txt", [f"BJ92{d:04d}" for d in range(270)])
    result = runner.invoke(
        app,
        [
            "data", "plan",
            "--start", days[0].isoformat(),
            "--end", days[-1].isoformat(),
            "--symbols", str(universe),
            "--calendar-file", str(calendar),
        ],
    )
    assert result.exit_code == 1, result.output
    assert "额度闸门拦下" in result.output
    assert "月度额度 5 次" in result.output


def test_plan_rejects_unknown_field(market: PartitionStore, tmp_path: Path) -> None:
    syms = symbols_file(tmp_path / "symbols.txt", ["SH600000"])
    calendar = symbols_file(tmp_path / "calendar.txt", [D1.isoformat()])
    result = runner.invoke(
        app,
        [
            "data", "plan", "--start", D1.isoformat(), "--end", D1.isoformat(),
            "--symbols", str(syms), "--calendar-file", str(calendar), "--fields", "close,nope",
        ],
    )
    assert result.exit_code != 0
    assert "未知字段" in result.output
