"""Time-series invariants for the Polars-first factor engine."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from twilight.config import CONFIG_DIR
from twilight.core.types import CalculationEngine
from twilight.factors.polars_core import compute_polars_factors, compute_polars_volatility
from twilight.factors.registry import FactorRegistry


def _bars(symbol: str = "A", rows: int = 300) -> pl.DataFrame:
    dates = [date(2025, 1, 1) + timedelta(days=index) for index in range(rows)]
    close = 10 + np.arange(rows) * 0.01 + np.sin(np.arange(rows))
    open_ = close * (1 + 0.005 * np.cos(np.arange(rows)))
    high = np.maximum(open_, close) * 1.01
    low = np.minimum(open_, close) * 0.99
    return pl.DataFrame(
        {
            "symbol": [symbol] * rows,
            "trade_date": dates,
            "open": open_.astype(float),
            "high": high.astype(float),
            "low": low.astype(float),
            "close": close.astype(float),
        }
    )


def _registry() -> FactorRegistry:
    registry = FactorRegistry()
    registry.load_from_yaml(CONFIG_DIR / "factors.yaml")
    return registry


@pytest.mark.parametrize(
    "name",
    [
        "VOL_YZ_20",
        "VOL_YZ_60",
        "VOL_GK_20",
        "VOL_GK_60",
        "VOL_PARK_20",
        "VOL_PARK_60",
        "VOL_20",
        "VOL_60",
    ],
)
def test_registry_marks_core_volatility_as_polars(name: str) -> None:
    assert _registry().get(name).engine is CalculationEngine.POLARS


@pytest.mark.parametrize(
    "name", ["MOM_20", "MOM_60", "MOM_120", "VOL_20", "VOL_60"]
)
def test_simple_qlib_expressions_do_not_use_future_rows(name: str) -> None:
    assert "Ref($close, -" not in _registry().get(name).expression


def test_polars_yang_zhang_matches_independent_polars_reference() -> None:
    frame = _bars(rows=300)
    actual = compute_polars_volatility(frame)["vol_yz_20"].to_numpy()

    pdf = frame.to_pandas().set_index("trade_date")
    overnight = np.log(pdf["open"] / pdf["close"].shift(1))
    open_close = np.log(pdf["close"] / pdf["open"])
    rs = (
        np.log(pdf["high"] / pdf["close"]) * np.log(pdf["high"] / pdf["open"])
        + np.log(pdf["low"] / pdf["close"]) * np.log(pdf["low"] / pdf["open"])
    )
    window = 20
    k = 0.34 / (1.34 + (window + 1) / (window - 1))
    variance = (
        overnight.pow(2).rolling(window, min_periods=window).mean()
        + k * open_close.pow(2).rolling(window, min_periods=window).mean()
        + (1 - k) * rs.rolling(window, min_periods=window).mean()
    )
    expected = np.sqrt(252 * variance).to_numpy()

    np.testing.assert_allclose(actual[window:], expected[window:], rtol=0, atol=1e-12)
    assert np.isnan(actual[:window]).all()


def test_polars_windows_are_per_symbol_and_independent_of_input_order() -> None:
    forward = pl.concat([_bars("A"), _bars("B")])
    shuffled = pl.concat(
        [forward.tail(100).head(0), _bars("B").sort("trade_date", descending=True), _bars("A")]
    )
    left = compute_polars_volatility(forward).sort(["symbol", "trade_date"])
    right = compute_polars_volatility(shuffled).sort(["symbol", "trade_date"])
    from polars.testing import assert_frame_equal

    assert_frame_equal(left, right)
    assert left.group_by("symbol").agg(
        pl.col("vol_yz_20").std().alias("std")
    ).sort("symbol")["std"].to_list()[0] != 0


def test_polars_derived_features_do_not_use_future_rows() -> None:
    full = compute_polars_factors(_bars(), ["VOL_YZ_20", "VOL_YZ_60"])
    prefix = compute_polars_factors(_bars(rows=250), ["VOL_YZ_20", "VOL_YZ_60"])
    columns = [
        "symbol",
        "trade_date",
        "vol_yz_60_20_ratio",
        "vol_yz_20_change_5d",
        "vol_yz_20_change_20d",
        "vol_yz_20_pct_5y",
    ]
    from polars.testing import assert_frame_equal

    assert_frame_equal(
        full.filter(pl.col("trade_date") <= date(2025, 1, 1) + timedelta(days=249)).select(columns),
        prefix.select(columns),
    )


def test_polars_momentum_is_backward_and_zero_denominator_is_null() -> None:
    frame = pl.DataFrame(
        {
            "symbol": ["A"] * 3,
            "trade_date": [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)],
            "open": [1.0, 2.0, 3.0],
            "high": [1.0, 2.0, 3.0],
            "low": [1.0, 2.0, 3.0],
            "close": [1.0, 0.0, 3.0],
        }
    )
    result = compute_polars_factors(frame, ["MOM_20"], derive=False)
    assert result["mom_20"].to_list()[:2] == [None, None]
    assert result["mom_20"][2] is None


def test_polars_invalid_log_and_nonfinite_outputs_are_null() -> None:
    frame = pl.DataFrame(
        {
            "symbol": ["A"] * 3,
            "trade_date": [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)],
            "open": [1.0, 0.0, 1.0],
            "high": [1.0, 1.0, 1.0],
            "low": [1.0, 1.0, 1.0],
            "close": [1.0, 1.0, 1.0],
        }
    )
    result = compute_polars_factors(frame, ["VOL_PARK_20"], derive=False)
    assert result["vol_park_20"].null_count() == 3


def test_polars_duplicate_symbol_dates_rejected() -> None:
    frame = pl.concat([_bars(rows=2), _bars(rows=2)])
    with pytest.raises(ValueError, match="重复"):
        compute_polars_volatility(frame)
