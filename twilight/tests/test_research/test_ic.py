"""compute_ic 的 Rank/Pearson 两分支与退化截面。"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from twilight.research.ic_analysis import compute_ic


def _panel(n: int = 30) -> tuple[pl.DataFrame, pl.DataFrame]:
    dates = [date(2024, 1, 2), date(2024, 1, 3)]
    factors: list[dict[str, object]] = []
    rets: list[dict[str, object]] = []
    for dt in dates:
        for i in range(n):
            factors.append({"symbol": f"S{i:03d}", "date": dt, "MOM": float(i)})
            rets.append({"symbol": f"S{i:03d}", "date": dt, "forward_return": 2.0 * i + 1.0})
    return pl.DataFrame(factors), pl.DataFrame(rets)


def test_rank_ic_is_one_for_perfectly_monotone_section() -> None:
    factor_df, return_df = _panel()

    result = compute_ic(factor_df, return_df, "MOM", method="rank")

    assert len(result.ic_series) == 2
    assert result.ic_mean == pytest.approx(1.0)
    assert result.ic_positive_rate == 1.0
    assert all(isinstance(v, float) for v in result.ic_series)


def test_normal_ic_uses_pearson() -> None:
    factor_df, return_df = _panel()

    result = compute_ic(factor_df, return_df, "MOM", method="normal")

    assert result.ic_mean == pytest.approx(1.0)


def test_rank_ic_is_negative_when_returns_are_inverted() -> None:
    factor_df, return_df = _panel()
    return_df = return_df.with_columns((-pl.col("forward_return")).alias("forward_return"))

    result = compute_ic(factor_df, return_df, "MOM")

    assert result.ic_mean == pytest.approx(-1.0)
    assert result.ic_positive_rate == 0.0


def test_degenerate_section_has_zero_ir_not_nan() -> None:
    factor_df, return_df = _panel()

    result = compute_ic(factor_df, return_df, "MOM")

    assert result.ic_std == pytest.approx(0.0)
    assert result.ir == 0.0
