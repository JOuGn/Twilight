"""cross_sectional_wls：权重数组传给 statsmodels 后仍应恢复真实 beta。"""

from __future__ import annotations

from datetime import date

import numpy as np
import polars as pl
import pytest

from twilight.risk.regression import cross_sectional_wls


def _section(n: int = 80) -> pl.DataFrame:
    rng = np.random.default_rng(7)
    mom = rng.normal(size=n)
    cap = np.abs(rng.normal(loc=100.0, scale=30.0, size=n))
    y = 0.02 * mom + rng.normal(scale=0.002, size=n)
    return pl.DataFrame(
        {
            "symbol": [f"S{i:03d}" for i in range(n)],
            "date": [date(2024, 1, 2)] * n,
            "MOM": mom,
            "market_cap": cap,
            "forward_return": y,
        }
    )


def test_wls_recovers_beta_and_reports_t_stat() -> None:
    result = cross_sectional_wls(_section(), ["MOM"])

    assert result.factor_returns["MOM"] == pytest.approx(0.02, abs=0.006)
    assert result.t_stats["MOM"] > 2.0
    assert 0.0 < result.r_squared <= 1.0


def test_weights_are_optional() -> None:
    df = _section().drop("market_cap")

    result = cross_sectional_wls(df, ["MOM"])

    assert result.factor_returns["MOM"] == pytest.approx(0.02, abs=0.006)


def test_insufficient_rows_return_empty_result() -> None:
    result = cross_sectional_wls(_section(n=4), ["MOM"])

    assert result.factor_returns == {}
    assert result.t_stats == {}
