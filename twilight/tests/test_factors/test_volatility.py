"""Volatility expression and derived-feature tests."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from twilight.config import CONFIG_DIR
from twilight.factors.registry import FactorRegistry
from twilight.factors.volatility import (
    derive_volatility_features,
    garman_klass_expression,
    parkinson_expression,
    yang_zhang_expression,
)


def _registry() -> FactorRegistry:
    registry = FactorRegistry()
    registry.load_from_yaml(CONFIG_DIR / "factors.yaml")
    return registry


@pytest.mark.parametrize(
    "name,builder",
    [
        ("VOL_YZ_20", lambda: yang_zhang_expression(20)),
        ("VOL_YZ_60", lambda: yang_zhang_expression(60)),
        ("VOL_GK_20", lambda: garman_klass_expression(20)),
        ("VOL_GK_60", lambda: garman_klass_expression(60)),
        ("VOL_PARK_20", lambda: parkinson_expression(20)),
        ("VOL_PARK_60", lambda: parkinson_expression(60)),
    ],
)
def test_registered_expressions_match_single_formula_source(name, builder):
    assert _registry().get(name).expression == builder()


@pytest.mark.parametrize(
    "expression",
    [
        yang_zhang_expression(20),
        garman_klass_expression(20),
        parkinson_expression(20),
    ],
)
def test_qlib_can_parse_volatility_expressions(expression):
    from qlib.config import C
    from qlib.data.data import ExpressionProvider
    from qlib.data.ops import register_all_ops

    register_all_ops(C)

    class DummyProvider(ExpressionProvider):
        def expression(self, instrument, field, start_time=None, end_time=None, freq="day"):
            raise NotImplementedError

    parsed = DummyProvider().get_expression_instance(expression)

    assert parsed is not None


def _frame(rows: int = 300, symbol: str = "SH600000") -> pl.DataFrame:
    start = date(2025, 1, 1)
    values = [0.1 + index * 0.001 for index in range(rows)]
    return pl.DataFrame(
        {
            "symbol": [symbol] * rows,
            "trade_date": [start + timedelta(days=index) for index in range(rows)],
            "vol_yz_20": values,
            "vol_yz_60": [value * 1.5 for value in values],
        }
    )


def test_derived_features_are_right_aligned_and_grouped_by_symbol():
    frame = pl.concat([_frame(), _frame(symbol="SZ000001")])
    derived = derive_volatility_features(frame, history_window=260, min_samples=252)

    latest = derived.filter(
        (pl.col("symbol") == "SH600000")
        & (pl.col("factor_name") == "vol_yz_60_20_ratio")
    ).sort("trade_date")
    assert latest["value"][-1] == pytest.approx(1.5)

    change = derived.filter(
        (pl.col("symbol") == "SH600000")
        & (pl.col("factor_name") == "vol_yz_20_change_5d")
    ).sort("trade_date")
    assert change["value"][-1] == pytest.approx((0.1 + 299 * 0.001) / (0.1 + 294 * 0.001) - 1)

    percentile = derived.filter(
        (pl.col("symbol") == "SH600000")
        & (pl.col("factor_name") == "vol_yz_20_pct_5y")
    ).sort("trade_date")
    assert percentile["value"][-1] == pytest.approx(1.0)
    assert percentile["value"][:251].null_count() == 251


def test_derived_features_do_not_use_future_rows():
    full = derive_volatility_features(_frame(), history_window=260, min_samples=252)
    prefix = derive_volatility_features(_frame(250), history_window=260, min_samples=252)

    full_prefix = full.filter(pl.col("trade_date") <= date(2025, 1, 1) + timedelta(days=249))
    from polars.testing import assert_frame_equal

    assert_frame_equal(
        full_prefix.sort(["symbol", "trade_date", "factor_name"]),
        prefix.sort(["symbol", "trade_date", "factor_name"]),
    )


def test_zero_short_volatility_returns_null_ratio():
    frame = _frame(5).with_columns(pl.lit(0.0).alias("vol_yz_20"))
    derived = derive_volatility_features(frame, history_window=5, min_samples=2)

    ratio = derived.filter(pl.col("factor_name") == "vol_yz_60_20_ratio")
    assert ratio["value"].null_count() == ratio.height
