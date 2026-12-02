"""`data update` 命令层测试：节假日空跑、失败非零退出。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from twilight.config import DataConfig, Settings
from twilight.data.store import PART_FILE_NAME
from twilight.data.update import RAW_DATASET
from twilight.main import app

runner = CliRunner()

SYMBOLS = ["SH600000", "SZ000001"]


class FakeUpdateSource:
    name = "fake"

    def __init__(self, *, calendar: list[date], fail: tuple[str, ...] = ()) -> None:
        self.calendar = calendar
        self.fail = set(fail)

    def __enter__(self) -> FakeUpdateSource:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        if symbol in self.fail:
            raise RuntimeError(f"接口错误 {symbol}")
        days = [d for d in self.calendar if start <= d <= end]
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
                "tradestatus": [1] * n,
                "pct_chg": [0.01] * n,
                "is_st": [0] * n,
            }
        )

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        return [d for d in self.calendar if start <= d <= end]

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        return pl.DataFrame({"symbol": SYMBOLS})


@pytest.fixture
def market(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        "twilight.config.get_settings",
        lambda: Settings(data=DataConfig(data_dir=tmp_path / "data")),
    )
    return tmp_path / "data" / "market"


def use_fake(monkeypatch: pytest.MonkeyPatch, fake: FakeUpdateSource) -> None:
    monkeypatch.setattr("twilight.data.sources.BaostockSource", lambda: fake)


def test_update_skips_holiday_and_exits_zero(market: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_fake(monkeypatch, FakeUpdateSource(calendar=[]))

    result = runner.invoke(app, ["data", "update", "--date", "2026-10-05"])
    assert result.exit_code == 0, result.output
    assert "无需更新" in result.output
    assert not (market / RAW_DATASET).exists()


def test_update_writes_partition_and_exits_zero(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, FakeUpdateSource(calendar=[date(2026, 10, 8)]))

    result = runner.invoke(app, ["data", "update", "--date", "2026-10-08"])
    assert result.exit_code == 0, result.output
    assert "dt=2026: 2 行" in result.output
    assert "[green]增量更新完成[/green]" not in result.output  # 样式标签不该原样打出来
    assert "增量更新完成" in result.output
    assert (market / RAW_DATASET / "dt=2026" / PART_FILE_NAME).exists()


def test_update_exits_nonzero_when_a_symbol_fails(
    market: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(
        monkeypatch,
        FakeUpdateSource(calendar=[date(2026, 10, 8)], fail=("SZ000001",)),
    )

    result = runner.invoke(app, ["data", "update", "--date", "2026-10-08"])
    assert result.exit_code == 1
    assert "SZ000001: RuntimeError: 接口错误 SZ000001" in result.output
    assert "1 只取数失败" in result.output


def test_update_rejects_unknown_source(market: Path) -> None:
    result = runner.invoke(app, ["data", "update", "--source", "tushare"])
    assert result.exit_code != 0
    assert "暂不支持取数源" in result.output
