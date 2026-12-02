"""PG-backed research bridge and Polars production job tests."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from twilight.config import CONFIG_DIR
from twilight.factors.pg_qlib import evaluate_expressions
from twilight.factors.registry import FactorRegistry
from twilight.jobs.compute import PgFactorJob


def _bars(symbol: str = "600000.SH", rows: int = 300) -> list[dict]:
    dates = pd.bdate_range("2025-01-01", periods=rows)
    close = 10 + np.arange(rows) * 0.01 + np.sin(np.arange(rows))
    open_ = close * (1 + 0.005 * np.cos(np.arange(rows)))
    high = np.maximum(open_, close) * 1.01
    low = np.minimum(open_, close) * 0.99
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        {
            "symbol": symbol,
            "exchange": "SSE",
            "market": "cn",
            "trade_date": dates[index].date(),
            "open": float(open_[index]),
            "high": float(high[index]),
            "low": float(low[index]),
            "close": float(close[index]),
            "volume": 1000.0,
            "source_time": now,
            "available_at": now,
        }
        for index in range(rows)
    ]


def test_pg_qlib_research_bridge_preserves_pandas_interface() -> None:
    frame = pd.DataFrame(_bars(rows=25)).set_index("trade_date")
    result = evaluate_expressions(
        frame, {"ret": "$close / Ref($close, 1) - 1"}, symbol="600000.SH"
    )["ret"]

    assert isinstance(result, pd.Series)
    assert result.index.equals(frame.index)
    assert result.iloc[0] != result.iloc[0]  # Qlib Ref leaves the first row NaN.
    assert result.iloc[1:].notna().all()


def test_pg_qlib_does_not_mutate_qlib_operator_registry() -> None:
    from qlib.data import ops

    original = ops.Operators._ops.copy()
    frame = pd.DataFrame(_bars(rows=25)).set_index("trade_date")
    evaluate_expressions(frame, {"x": "$close"}, symbol="600000.SH")
    assert ops.Operators._ops == original


def test_pg_qlib_rejects_duplicate_or_unsorted_dates() -> None:
    frame = pd.DataFrame(_bars()).set_index("trade_date")
    with pytest.raises(ValueError, match="唯一且升序"):
        evaluate_expressions(frame.iloc[::-1], {"x": "$close"}, symbol="600000.SH")
    with pytest.raises(ValueError, match="唯一且升序"):
        evaluate_expressions(
            pd.concat([frame, frame.iloc[[-1]]]), {"x": "$close"}, symbol="600000.SH"
        )


def test_pg_qlib_does_not_execute_builtins() -> None:
    frame = pd.DataFrame(_bars(rows=2)).set_index("trade_date")
    with pytest.raises(NameError):
        evaluate_expressions(frame, {"x": "__import__('os').getcwd()"}, symbol="600000.SH")


class _Repository:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.written: list = []

    def fetch_equity_history(self, symbols, **kwargs):
        return [row for row in self.rows if row["symbol"] in symbols]

    def bulk_upsert_factor_values(self, values):
        self.written.extend(values)
        return len(values)


def _registry() -> FactorRegistry:
    registry = FactorRegistry()
    registry.load_from_yaml(CONFIG_DIR / "factors.yaml")
    return registry


def test_factor_job_writes_versioned_base_and_derived_values() -> None:
    rows = _bars()
    repository = _Repository(rows)
    report = PgFactorJob(repository, _registry(), batch_size=1).run(
        ["600000.SH"],
        ["VOL_YZ_20", "VOL_YZ_60"],
        date(2025, 1, 1),
        date(2025, 12, 31),
    )

    assert report.engine == "polars"
    assert report.rows_read == 300
    assert report.rows_written == len(repository.written)
    names = {value.factor_name for value in repository.written}
    assert names == {
        "VOL_YZ_20",
        "VOL_YZ_60",
        "VOL_YZ_60_20_RATIO",
        "VOL_YZ_20_CHANGE_5D",
        "VOL_YZ_20_CHANGE_20D",
        "VOL_YZ_20_PCT_5Y",
    }
    assert all(value.source == "polars_pg" for value in repository.written)
    assert all(value.factor_version == "v1" for value in repository.written)
    assert all(value.exchange == "SSE" for value in repository.written)
    assert all(value.trade_date >= date(2025, 1, 1) for value in repository.written)
    assert all(value.available_at >= value.source_time for value in repository.written)
    assert report.null_values > 0


def test_factor_job_batches_and_skips_symbols_without_bars() -> None:
    repository = _Repository(_bars("600000.SH") + _bars("000001.SZ"))
    report = PgFactorJob(repository, _registry(), batch_size=1).run(
        ["600000.SH", "000001.SZ", "999999.SZ"],
        ["VOL_YZ_20", "VOL_YZ_60"],
        date(2025, 1, 1),
        date(2025, 12, 31),
    )
    assert report.symbols == 3
    assert {value.symbol for value in repository.written} == {"600000.SH", "000001.SZ"}


def test_factor_job_rejects_qlib_factor_without_changing_qilib_behavior() -> None:
    repository = _Repository(_bars(rows=2))
    with pytest.raises(ValueError, match="仅支持 Polars"):
        PgFactorJob(repository, _registry(), batch_size=1).run(
            ["600000.SH"], ["ROE"], date(2025, 1, 1), date(2025, 12, 31)
        )
