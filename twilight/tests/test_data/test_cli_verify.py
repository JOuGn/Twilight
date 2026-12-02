"""`twilight data verify` 的端到端退出码。"""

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

_DF = pl.DataFrame(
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


def _point_settings_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(data=DataConfig(data_dir=tmp_path / "data"))
    monkeypatch.setattr("twilight.config.get_settings", lambda: settings)


def test_verify_passes_on_empty_market(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _point_settings_at(tmp_path, monkeypatch)

    result = runner.invoke(app, ["data", "verify"])
    assert result.exit_code == 0, result.output
    assert "完整性对账通过" in result.output


def test_verify_exits_nonzero_on_tampered_partition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = PartitionStore(tmp_path / "data" / "market")
    record = store.write_partition("daily_bars_raw", "2024", _DF, source="unit")
    path = tmp_path / "data" / "market" / record.file

    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    _point_settings_at(tmp_path, monkeypatch)

    result = runner.invoke(app, ["data", "verify"])
    assert result.exit_code == 1
    assert "校验和不符" in result.output
    assert "daily_bars_raw/2024" in result.output
