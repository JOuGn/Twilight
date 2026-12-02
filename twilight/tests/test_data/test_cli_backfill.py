"""`data backfill` / `data finalize` 的端到端命令测试（假取数源，不联网）。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from twilight.config import DataConfig, Settings
from twilight.data.backfill import RAW_DATASET
from twilight.main import app

runner = CliRunner()

UNIVERSE = ["SH600000", "SZ000001", "SH600001"]


def _bars(symbol: str) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": [symbol, symbol],
            "date": [date(2023, 12, 29), date(2024, 1, 2)],
            "open": [10.0, 10.2],
            "high": [10.5, 10.8],
            "low": [9.5, 10.1],
            "close": [10.2, 10.5],
            "preclose": [10.0, 10.2],
            "volume": [1_000_000.0, 2_000_000.0],
            "amount": [10_000_000.0, 20_000_000.0],
            "turn": [0.5, 0.6],
            "tradestatus": [1, 1],
            "pct_chg": [0.02, 0.03],
            "is_st": [0, 0],
        }
    )


class FakeSource:
    """同时充当 CLI 里的 BaostockSource：需要会话上下文与主档接口。"""

    name = "fake"

    def __init__(
        self, *, fail: tuple[str, ...] = (), universe: list[str] | None = None
    ) -> None:
        self.fail = set(fail)
        self.universe = universe or UNIVERSE
        self.opened = 0
        self.closed = 0

    def __enter__(self) -> FakeSource:
        self.opened += 1
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.closed += 1

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        if symbol in self.fail:
            raise RuntimeError(f"接口错误 {symbol}")
        return _bars(symbol)

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        return pl.DataFrame({"symbol": self.universe})

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        return [date(2023, 12, 29), date(2024, 1, 2)]


@pytest.fixture
def market(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        "twilight.config.get_settings",
        lambda: Settings(data=DataConfig(data_dir=tmp_path / "data")),
    )
    return tmp_path / "data" / "market"


def use_fake(monkeypatch: pytest.MonkeyPatch, fake: FakeSource) -> None:
    monkeypatch.setattr("twilight.data.sources.BaostockSource", lambda: fake)


def test_backfill_then_finalize_then_verify(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSource()
    use_fake(monkeypatch, fake)

    result = runner.invoke(
        app,
        ["data", "backfill", "--start", "2000-01-01", "--end", "2026-09-30", "--batch-size", "2"],
    )
    assert result.exit_code == 0, result.output
    assert "待回填 3/3 只" in result.output
    assert "本次取数成功 3 只" in result.output
    assert fake.opened == fake.closed == 1
    assert sorted(p.name for p in (market / "_staging" / RAW_DATASET).glob("batch_*.parquet")) == [
        "batch_00001.parquet",
        "batch_00002.parquet",
    ]

    finalized = runner.invoke(app, ["data", "finalize"])
    assert finalized.exit_code == 0, finalized.output
    assert "dt=2023: 3 行" in finalized.output
    assert "dt=2024: 3 行" in finalized.output
    assert "[green]" not in finalized.output  # markup=False 会把样式标签原样打出来
    assert (market / RAW_DATASET / "dt=2023" / "part-0.parquet").exists()

    verified = runner.invoke(app, ["data", "verify"])
    assert verified.exit_code == 0, verified.output
    assert "完整性对账通过" in verified.output


def test_backfill_reports_failed_symbols_without_failing(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, FakeSource(fail=("SH600001",)))

    result = runner.invoke(app, ["data", "backfill"])
    assert result.exit_code == 0, result.output
    assert "失败登记 1 只" in result.output
    assert "SH600001: RuntimeError: 接口错误 SH600001" in result.output


def test_backfill_reads_and_normalizes_symbol_file(
    market: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_fake(monkeypatch, FakeSource())
    listed = tmp_path / "universe.txt"
    listed.write_text("sh.600000\n# 注释行\n600000.SH\n\nSZ000001\n", encoding="utf-8")

    result = runner.invoke(app, ["data", "backfill", "--symbols", str(listed)])
    assert result.exit_code == 0, result.output
    assert "待回填 2/2 只" in result.output


def test_backfill_rejects_unknown_source(market: Path) -> None:
    result = runner.invoke(app, ["data", "backfill", "--source", "tushare"])
    assert result.exit_code != 0
    assert "暂不支持取数源" in result.output


def test_backfill_exits_nonzero_when_breaker_trips(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codes = [f"SH60{i:04d}" for i in range(12)]
    use_fake(monkeypatch, FakeSource(fail=tuple(codes), universe=codes))

    result = runner.invoke(app, ["data", "backfill"])
    assert result.exit_code == 1
    assert "作业未跑完" in result.output
    assert "重跑本命令会自动只补未完成票" in result.output


def test_finalize_without_staging_batches_fails_loudly(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, FakeSource())

    result = runner.invoke(app, ["data", "finalize"])
    assert result.exit_code != 0
    assert isinstance(result.exception, FileNotFoundError)


def test_resolve_universe_defaults_to_listed_only() -> None:
    """命令层解析票池时必须把 listed_only=True 传给源；退市票不该进回填计划。"""
    from twilight.main import _resolve_universe

    class Stub:
        def __init__(self) -> None:
            self.kwargs: dict[str, object] = {}

        def fetch_instruments(self, *, listed_only: bool = False, as_of=None) -> pl.DataFrame:
            self.kwargs = {"listed_only": listed_only, "as_of": as_of}
            return pl.DataFrame({"symbol": ["SH600000", "SZ000001"]})

    stub = Stub()
    assert _resolve_universe(stub, None, "baostock") == ["SH600000", "SZ000001"]
    assert stub.kwargs["listed_only"] is True
    assert _resolve_universe(stub, None, "baostock", listed_only=False) == [
        "SH600000",
        "SZ000001",
    ]
    assert stub.kwargs["listed_only"] is False
