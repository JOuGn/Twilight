"""pytest 全局 fixtures。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest


@pytest.fixture
def sample_price_df() -> pl.DataFrame:
    """示例行情数据。"""
    return pl.DataFrame({
        "symbol": ["SH600000"] * 5 + ["SZ000001"] * 5,
        "date": [date(2024, 1, i) for i in range(1, 6)] * 2,
        "open": [10.0, 10.1, 10.2, 10.3, 10.4] * 2,
        "high": [10.5, 10.6, 10.7, 10.8, 10.9] * 2,
        "low": [9.8, 9.9, 10.0, 10.1, 10.2] * 2,
        "close": [10.2, 10.3, 10.4, 10.5, 10.6] * 2,
        "volume": [1000000] * 10,
    })


@pytest.fixture
def sample_factor_df() -> pl.DataFrame:
    """示例因子数据。"""
    return pl.DataFrame({
        "symbol": ["SH600000"] * 5 + ["SZ000001"] * 5,
        "date": [date(2024, 1, i) for i in range(1, 6)] * 2,
        "MOM_20": [0.01, 0.02, 0.03, 0.04, 0.05] * 2,
    })


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    """临时数据目录。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    return data_dir
