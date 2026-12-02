"""WLS 回归 + Newey-West 标准误（statsmodels）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import polars as pl

from twilight.core.logger import logger


@dataclass
class RegressionResult:
    """截面回归结果。"""

    date: object
    factor_returns: dict[str, float] = field(default_factory=dict)
    t_stats: dict[str, float] = field(default_factory=dict)
    r_squared: float = 0.0
    residuals: np.ndarray | None = None


def cross_sectional_wls(
    df: pl.DataFrame,
    factor_cols: list[str],
    return_col: str = "forward_return",
    weight_col: str = "market_cap",
) -> RegressionResult:
    """单期截面 WLS 回归。

    y = X @ beta + epsilon
    权重 = sqrt(流通市值)

    Args:
        df: 单期截面数据
        factor_cols: 因子列名
        return_col: 收益率列名
        weight_col: 权重列名（市值）
    """
    import statsmodels.api as sm

    y = df[return_col].to_numpy()
    X = df.select(factor_cols).to_numpy()

    # 权重
    if weight_col in df.columns:
        w = np.sqrt(df[weight_col].to_numpy().astype(float))
        w = np.nan_to_num(w, nan=1.0)
    else:
        w = np.ones(len(y))

    # 去 NaN
    mask = ~(np.isnan(y) | np.any(np.isnan(X), axis=1) | np.isnan(w))
    y, X, w = y[mask], X[mask], w[mask]

    if len(y) < len(factor_cols) + 5:
        return RegressionResult(date=None)

    X_const = sm.add_constant(X)
    # statsmodels 没有类型存根，weights 形参被从默认值 1. 推断成 float，实际接受数组
    model = sm.WLS(y, X_const, weights=cast("Any", w)).fit(cov_type="HC1")  # Newey-West 近似

    factor_returns = {}
    t_stats = {}
    for i, col in enumerate(factor_cols):
        factor_returns[col] = float(model.params[i + 1])
        t_stats[col] = float(model.tvalues[i + 1])

    return RegressionResult(
        date=None,
        factor_returns=factor_returns,
        t_stats=t_stats,
        r_squared=float(model.rsquared),
        residuals=model.resid,
    )


def run_panel_regression(
    panel_df: pl.DataFrame,
    factor_cols: list[str],
    return_col: str = "forward_return",
    weight_col: str = "market_cap",
) -> list[RegressionResult]:
    """面板回归：逐期截面 WLS。

    Args:
        panel_df: 面板数据 [symbol, date, factors..., return]
        factor_cols: 因子列名
        return_col: 收益率列名
        weight_col: 权重列名

    Returns:
        每期回归结果列表
    """
    dates = panel_df["date"].unique().sort().to_list()
    results = []

    for dt in dates:
        cs = panel_df.filter(pl.col("date") == dt)
        if cs.height < 30:
            continue

        result = cross_sectional_wls(cs, factor_cols, return_col, weight_col)
        result.date = dt
        results.append(result)

    logger.info(f"面板回归完成: {len(results)} 期, 因子: {factor_cols}")
    return results
