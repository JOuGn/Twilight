"""run_layered_backtest 的分组、单调性与退化输入。"""

from __future__ import annotations

from datetime import date

import numpy as np
import polars as pl
import pytest

from twilight.backtest.single_factor import run_layered_backtest

N_GROUPS = 5


def _panel(n_symbols: int = 50, n_dates: int = 6) -> tuple[pl.DataFrame, pl.DataFrame]:
    factors: list[dict[str, object]] = []
    rets: list[dict[str, object]] = []
    for day in range(n_dates):
        dt = date(2024, 1, 2 + day)
        for i in range(n_symbols):
            factors.append({"symbol": f"S{i:03d}", "date": dt, "MOM": float(i)})
            rets.append({"symbol": f"S{i:03d}", "date": dt, "forward_return": 0.0001 * i})
    return pl.DataFrame(factors), pl.DataFrame(rets)


def test_groups_are_monotone_and_monotonicity_is_one() -> None:
    factor_df, return_df = _panel()

    result = run_layered_backtest(factor_df, return_df, "MOM", n_groups=N_GROUPS)

    assert result.n_groups == N_GROUPS
    assert len(result.group_returns) == N_GROUPS
    group_means = [float(np.mean(result.group_returns[g])) for g in range(1, N_GROUPS + 1)]
    assert group_means == sorted(group_means)
    assert result.monotonicity == pytest.approx(1.0)


def test_long_short_spread_is_positive() -> None:
    factor_df, return_df = _panel()

    result = run_layered_backtest(factor_df, return_df, "MOM", n_groups=N_GROUPS)

    assert len(result.long_short_return) == 6
    assert all(v > 0 for v in result.long_short_return)


def test_small_section_is_skipped_without_crashing() -> None:
    """截面不足 n_groups*5 时应整期跳过，而不是切出空组后崩掉。"""
    factor_df, return_df = _panel(n_symbols=10)

    result = run_layered_backtest(factor_df, return_df, "MOM", n_groups=N_GROUPS)

    assert all(len(v) == 0 for v in result.group_returns.values())
    assert result.long_short_metrics == {}
