"""`data` 命令层的 iFinD 接线测试：源名校验、门禁降级、票号清单缺失的报错、日内落盘。

不联网：只替换 `twilight.data.sources` 里的适配器类，命令层与作业层走真实代码路径。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from twilight.config import DataConfig, Settings
from twilight.data.backfill import RAW_DATASET
from twilight.data.canonical import CANONICAL_DATASET, IFIND_RAW_DATASET
from twilight.data.hourly import HOURLY_DATASET
from twilight.data.store import PART_FILE_NAME, PartitionStore
from twilight.main import app

runner = CliRunner()

CALENDAR = [date(2026, 10, 30), date(2026, 11, 2), date(2026, 11, 3)]


class FakeIfindDaily:
    """按 iFinD 真实形态返回：tradestatus/is_st 结构上为 null。"""

    name = "ifind"

    def __init__(self, *, universe_error: Exception | None = None) -> None:
        self.universe_error = universe_error

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        days = [d for d in CALENDAR if start <= d <= end]
        n = len(days)
        return pl.DataFrame(
            {
                "symbol": [symbol] * n,
                "date": days,
                "open": [10.0] * n,
                "high": [10.5] * n,
                "low": [9.5] * n,
                "close": [10.2] * n,
                "preclose": [10.0] * n,
                "volume": [1000.0] * n,
                "amount": [10000.0] * n,
                "turn": [0.1] * n,
                "tradestatus": [None] * n,
                "pct_chg": [0.01] * n,
                "is_st": [None] * n,
            }
        )

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        return [d for d in CALENDAR if start <= d <= end]

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        if self.universe_error:
            raise self.universe_error
        return pl.DataFrame({"symbol": ["SH600000", "SZ000001"]})


class FakeIfindHourly:
    name = "ifind"

    def __init__(self, *, bars: int = 2) -> None:
        self.bars = bars
        self.interval = 60

    def batches(self, symbols):
        return [list(symbols)]

    def fetch_intraday(self, symbols):
        rows = [
            {
                "symbol": s,
                "date": date(2026, 11, 4),
                "datetime": datetime(2026, 11, 4, h, m),
                "interval": "60m",
                "open": 10.0,
                "high": 10.5,
                "low": 9.5,
                "close": 10.2,
                "volume": 1000.0,
                "amount": 10200.0,
                "turn": 0.01,
                "pct_chg": 0.2,
            }
            for s in symbols
            for (h, m) in [(10, 30), (11, 30)][: self.bars]
        ]
        return pl.DataFrame(rows)


@pytest.fixture
def market(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        "twilight.config.get_settings",
        lambda: Settings(data=DataConfig(data_dir=tmp_path / "data")),
    )
    root = tmp_path / "data" / "market"
    root.mkdir(parents=True, exist_ok=True)
    return root


def symbols_file(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ─── 日线：源名与门禁 ─────────────────────────────────────────────────────────


def test_unknown_source_is_still_rejected(market: Path) -> None:
    result = runner.invoke(app, ["data", "update", "--source", "tushare"])
    assert result.exit_code != 0
    assert "暂不支持取数源" in result.output


def test_ifind_update_lands_its_own_raw_and_downgrades_the_gate(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """iFinD 行结构上缺 tradestatus/is_st，缺失率必然超 baostock 阈值 -> 必须降级而不是失败，
    也不能因此把停牌标记瞎填成 1。"""
    monkeypatch.setattr("twilight.data.sources.IfindDailySource", lambda **kw: FakeIfindDaily())
    syms = symbols_file(market.parent / "symbols.txt", ["SH600000", "SZ000001"])

    result = runner.invoke(
        app, ["data", "update", "--source", "ifind", "--symbols", str(syms), "--date", "2026-11-03"]
    )
    assert result.exit_code == 0, result.output
    assert "增量更新完成" in result.output
    assert (market / IFIND_RAW_DATASET / "dt=2026" / PART_FILE_NAME).exists()
    assert not (market / RAW_DATASET).exists(), "iFinD 不能写进 baostock 的 raw 数据集"
    df = pl.read_parquet(market / IFIND_RAW_DATASET / "dt=2026" / PART_FILE_NAME)
    # 6 行 × 13 列里 2 列恒空 = 15.4% 缺失率，超 baostock 口径的 10% 阈值。
    # 上面 exit_code==0 本身就是"门禁已降级"的证据：strict 档位会抛 QualityGateError 并以 1 退出。
    assert df["tradestatus"].null_count() == df.height
    assert df.height == 6


def test_ifind_backfill_without_symbols_explains_the_missing_master_table(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """iFinD 没有证券主档工具：缺 --symbols 时必须给出下一步，而不是裸 NotImplementedError。"""
    monkeypatch.setattr(
        "twilight.data.sources.IfindDailySource",
        lambda **kw: FakeIfindDaily(universe_error=NotImplementedError("无主档工具")),
    )
    result = runner.invoke(app, ["data", "backfill", "--source", "ifind"])
    assert result.exit_code != 0
    assert "--symbols" in result.output


# ─── 日内线 ───────────────────────────────────────────────────────────────────


def test_ifind_hourly_writes_partition_and_flags_partial(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """只回 2 根 bar（应有 4 根）必须被点名 —— 盘中跑就是这样，收盘后重跑覆盖。"""
    monkeypatch.setattr("twilight.data.sources.IfindHourlySource", lambda **kw: FakeIfindHourly())
    syms = symbols_file(market.parent / "symbols.txt", ["SH600000", "SZ000001"])

    result = runner.invoke(
        app, ["data", "ifind-hourly", "--date", "2026-11-04", "--symbols", str(syms)]
    )
    assert result.exit_code == 0, result.output
    assert "bar 根数不足 2 只" in result.output
    assert (market / HOURLY_DATASET / "dt=2026" / PART_FILE_NAME).exists()
    df = pl.read_parquet(market / HOURLY_DATASET / "dt=2026" / PART_FILE_NAME)
    assert df.height == 4
    # 右标口径必须原样落盘
    assert df["datetime"].to_list()[0].strftime("%H:%M") == "10:30"


def test_ifind_hourly_requires_a_symbol_list(market: Path) -> None:
    result = runner.invoke(app, ["data", "ifind-hourly"])
    assert result.exit_code != 0


# ─── canonical ────────────────────────────────────────────────────────────────


def seed(market: Path) -> None:
    store = PartitionStore(market)
    daily = {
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
    bs = pl.DataFrame(
        {
            "symbol": ["SH600000", "SH600000", "SZ000001"],
            "date": [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 3)],
            "open": [10.0, 10.2, 11.0],
            "high": [10.5, 10.6, 11.5],
            "low": [9.5, 9.6, 10.5],
            "close": [10.2, 10.4, 11.2],
            "preclose": [10.0, 10.2, 11.0],
            "volume": [1000.0, 1100.0, 2000.0],
            "amount": [10200.0, 11440.0, 22400.0],
            "turn": [0.1, 0.11, 0.2],
            "tradestatus": [1, 1, 1],
            "pct_chg": [0.5, 0.6, 0.7],
            "is_st": [0, 0, 0],
        },
        schema=daily,
    )
    fd = pl.DataFrame(
        {
            "symbol": ["SH600000", "BJ920799"],
            "date": [date(2026, 11, 3), date(2026, 11, 3)],
            "open": [10.2, 26.6],
            "high": [10.6, 28.4],
            "low": [9.6, 26.6],
            "close": [10.4, 27.4],
            "preclose": [10.2, 27.7],
            # 价与 baostock 一致，量额是四舍五入后的显示值（真实实测形态）
            "volume": [1101.0, 5395021.0],
            "amount": [11441.0, 147910000.0],
            "turn": [0.11, 4.4932],
            "tradestatus": [None, None],
            "pct_chg": [0.6, -0.97],
            "is_st": [None, None],
        },
        schema=daily,
    )
    store.write_partition(RAW_DATASET, "2026", bs, source="baostock")
    store.write_partition(IFIND_RAW_DATASET, "2026", fd, source="ifind")


def test_unify_dry_run_writes_nothing(market: Path) -> None:
    seed(market)
    result = runner.invoke(app, ["data", "unify-daily", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "预演完成" in result.output
    assert "仅 iFinD 1" in result.output
    assert not (market / CANONICAL_DATASET).exists()


def test_unify_write_produces_canonical_with_source_column(market: Path) -> None:
    seed(market)
    result = runner.invoke(app, ["data", "unify-daily", "--write"])
    assert result.exit_code == 0, result.output
    df = pl.read_parquet(market / CANONICAL_DATASET / "dt=2026" / PART_FILE_NAME)
    assert df.height == 4
    assert df.filter(pl.col("symbol") == "BJ920799")["_source"].to_list() == ["ifind"]
    # 口径在 2026-11-04 反转：两源都有时价格列取 iFinD，只有 baostock 的日期才归 baostock
    by_date = dict(
        df.filter(pl.col("symbol") == "SH600000")
        .select("date", "_source")
        .iter_rows()
    )
    assert by_date[date(2026, 11, 2)] == "baostock"
    assert by_date[date(2026, 11, 3)] == "ifind"


def test_ifind_reconcile_reports_field_diffs(market: Path) -> None:
    seed(market)
    result = runner.invoke(app, ["data", "ifind-reconcile"])
    assert result.exit_code == 0, result.output
    assert "field,comparable_rows,mismatch_rows" in result.output
    # 重叠键只有 SH600000/11-03 一个：价一致，量额因显示值舍入而各差 1 行
    assert "close,1,0" in result.output
    assert "volume,1,1" in result.output
    assert "amount,1,1" in result.output


def test_ifind_reconcile_without_ifind_raw_exits_nonzero(market: Path) -> None:
    result = runner.invoke(app, ["data", "ifind-reconcile"])
    assert result.exit_code == 1
    assert "需要两个源都有 raw" in result.output
