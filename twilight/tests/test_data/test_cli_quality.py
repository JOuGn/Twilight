"""`twilight data quality-check` 的端到端退出码。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from twilight.config import DataConfig, Settings
from twilight.data.store import PartitionStore
from twilight.main import app

runner = CliRunner()

_CLEAN = pl.DataFrame(
    {
        "symbol": ["SH600000", "SH600000"],
        "date": [date(2024, 1, 2), date(2024, 1, 3)],
        "open": [10.0, 10.1],
        "high": [10.5, 10.6],
        "low": [9.8, 9.9],
        "close": [10.2, 10.3],
        "volume": [1000, 1100],
    }
)

_DIRTY = _CLEAN.with_columns(pl.Series("high", [9.0, 10.6]))


def _point_settings_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(data=DataConfig(data_dir=tmp_path / "data"))
    monkeypatch.setattr("twilight.config.get_settings", lambda: settings)


def test_quality_check_passes_clean_partition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = PartitionStore(tmp_path / "data" / "market")
    store.write_partition("daily_bars_raw", "2024", _CLEAN, source="unit")
    _point_settings_at(tmp_path, monkeypatch)

    result = runner.invoke(app, ["data", "quality-check"])

    assert result.exit_code == 0, result.output
    assert "质量门禁通过" in result.output


def test_quality_check_exits_nonzero_on_dirty_partition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = PartitionStore(tmp_path / "data" / "market")
    store.write_partition("daily_bars_raw", "2024", _DIRTY, source="unit")
    _point_settings_at(tmp_path, monkeypatch)

    result = runner.invoke(app, ["data", "quality-check"])

    assert result.exit_code == 1
    assert "ohlc_consistency" in result.output
    assert "质量门禁未通过" in result.output


def test_quality_check_date_filter_narrows_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = PartitionStore(tmp_path / "data" / "market")
    store.write_partition("daily_bars_raw", "2024", _DIRTY, source="unit")
    _point_settings_at(tmp_path, monkeypatch)

    result = runner.invoke(app, ["data", "quality-check", "--date", "2024-01-03"])

    assert result.exit_code == 0, result.output


def test_quality_check_rejects_bad_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _point_settings_at(tmp_path, monkeypatch)

    result = runner.invoke(app, ["data", "quality-check", "--date", "2024-13-01"])

    assert result.exit_code != 0
    assert "YYYY-MM-DD" in result.output
