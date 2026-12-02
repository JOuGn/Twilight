"""因子统计检验：Fama-MacBeth、t检验、VIF。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from twilight.core.logger import logger


@dataclass
class FactorTestResult:
    """因子检验结果。"""

    factor_name: str
    t_stat: float
    p_value: float
    coef_mean: float
    coef_std: float
    significant: bool  # p < 0.05
    vif: float | None = None  # 方差膨胀因子（多因子时）


def fama_macbeth_test(
    factor_df: pl.DataFrame,
    return_df: pl.DataFrame,
    factor_cols: list[str],
) -> list[FactorTestResult]:
    """Fama-MacBeth 两阶段回归。

    第一阶段：每期截面回归得到因子收益率
    第二阶段：对因子收益率序列做 t 检验

    Args:
        factor_df: [symbol, date, factor_1, factor_2, ...]
        return_df: [symbol, date, forward_return]
        factor_cols: 因子列名列表

    Returns:
        每个因子的检验结果
    """
    import statsmodels.api as sm

    merged = factor_df.join(return_df, on=["symbol", "date"], how="inner")
    dates = merged["date"].unique().sort().to_list()

    # 第一阶段：逐期截面回归
    coef_series: dict[str, list[float]] = {col: [] for col in factor_cols}

    for dt in dates:
        cs = merged.filter(pl.col("date") == dt)
        if cs.height < 30:
            continue

        y = cs["forward_return"].to_numpy()
        X = cs.select(factor_cols).to_numpy()

        # 去 NaN
        mask = ~(np.isnan(y) | np.any(np.isnan(X), axis=1))
        y, X = y[mask], X[mask]
        if len(y) < 30:
            continue

        X_const = sm.add_constant(X)
        try:
            model = sm.OLS(y, X_const).fit()
            for i, col in enumerate(factor_cols):
                coef_series[col].append(model.params[i + 1])
        except Exception:
            continue

    # 第二阶段：t 检验
    results = []
    for col in factor_cols:
        coefs = np.array(coef_series[col])
        if len(coefs) < 10:
            results.append(
                FactorTestResult(
                    factor_name=col,
                    t_stat=0,
                    p_value=1,
                    coef_mean=0,
                    coef_std=0,
                    significant=False,
                )
            )
            continue

        coef_mean = float(np.mean(coefs))
        coef_std = float(np.std(coefs, ddof=1))
        t_stat = coef_mean / (coef_std / np.sqrt(len(coefs))) if coef_std > 0 else 0

        from scipy.stats import t as t_dist

        p_value = float(2 * (1 - t_dist.cdf(abs(t_stat), df=len(coefs) - 1)))

        results.append(
            FactorTestResult(
                factor_name=col,
                t_stat=t_stat,
                p_value=p_value,
                coef_mean=coef_mean,
                coef_std=coef_std,
                significant=p_value < 0.05,
            )
        )

        logger.info(
            f"Fama-MacBeth [{col}]: coef={coef_mean:.6f}, "
            f"t={t_stat:.2f}, p={p_value:.4f}, {'显著' if p_value < 0.05 else '不显著'}"
        )

    return results


def compute_vif(factor_df: pl.DataFrame, factor_cols: list[str]) -> dict[str, float]:
    """计算方差膨胀因子（多重共线性检测）。

    VIF > 10 表示严重共线性。
    """
    import statsmodels.api as sm

    X = factor_df.select(factor_cols).drop_nulls().to_numpy()
    if X.shape[0] < X.shape[1] + 1:
        return {col: float("nan") for col in factor_cols}

    vif_dict = {}
    for i, col in enumerate(factor_cols):
        y = X[:, i]
        X_others = np.delete(X, i, axis=1)
        X_const = sm.add_constant(X_others)
        try:
            r_squared = sm.OLS(y, X_const).fit().rsquared
            vif_dict[col] = 1 / (1 - r_squared) if r_squared < 1 else float("inf")
        except Exception:
            vif_dict[col] = float("nan")

    return vif_dict
