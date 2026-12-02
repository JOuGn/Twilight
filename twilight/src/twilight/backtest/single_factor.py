"""单因子分层回测（5组/10组）。"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import polars as pl

from twilight.backtest.metrics import compute_metrics
from twilight.core.logger import logger


@dataclass
class LayeredBacktestResult:
    """分层回测结果。"""

    factor_name: str
    n_groups: int
    group_returns: dict[int, list[float]] = field(default_factory=dict)
    group_metrics: dict[int, dict[str, float]] = field(default_factory=dict)
    long_short_return: list[float] = field(default_factory=list)
    long_short_metrics: dict[str, float] = field(default_factory=dict)
    monotonicity: float = 0.0  # 分组收益单调性（Spearman相关）


def run_layered_backtest(
    factor_df: pl.DataFrame,
    return_df: pl.DataFrame,
    factor_col: str,
    n_groups: int = 5,
) -> LayeredBacktestResult:
    """单因子分层回测。

    按因子值排序分成 N 组，计算每组每期等权收益。

    Args:
        factor_df: [symbol, date, {factor_col}]
        return_df: [symbol, date, forward_return]
        factor_col: 因子列名
        n_groups: 分组数（5 或 10）

    Returns:
        LayeredBacktestResult
    """
    merged = factor_df.join(return_df, on=["symbol", "date"], how="inner")
    dates = merged["date"].unique().sort().to_list()

    group_returns: dict[int, list[float]] = {g: [] for g in range(1, n_groups + 1)}

    for dt in dates:
        cs = merged.filter(pl.col("date") == dt).drop_nulls(subset=[factor_col])
        if cs.height < n_groups * 5:
            continue

        # 按因子值排序，分组
        cs = cs.sort(factor_col)
        group_size = cs.height // n_groups

        for g in range(1, n_groups + 1):
            start_idx = (g - 1) * group_size
            end_idx = g * group_size if g < n_groups else cs.height
            group_data = cs.slice(start_idx, end_idx - start_idx)
            rets = group_data["forward_return"].to_numpy()
            if rets.size:
                group_returns[g].append(float(np.mean(rets)))

    # 计算每组指标
    group_metrics = {}
    for g, rets in group_returns.items():
        if rets:
            group_metrics[g] = compute_metrics(np.array(rets))

    # 多空收益（Top - Bottom）
    long_short = []
    if group_returns[1] and group_returns[n_groups]:
        min_len = min(len(group_returns[1]), len(group_returns[n_groups]))
        long_short = [group_returns[n_groups][i] - group_returns[1][i] for i in range(min_len)]

    ls_metrics = compute_metrics(np.array(long_short)) if long_short else {}

    # 单调性：组序号与年化收益的 Spearman 相关
    group_annual_rets = [
        group_metrics.get(g, {}).get("annual_return", 0) for g in range(1, n_groups + 1)
    ]
    from scipy.stats import spearmanr

    if len(set(group_annual_rets)) > 1:
        mono_corr = float(np.asarray(spearmanr(range(1, n_groups + 1), group_annual_rets)[0]))
        monotonicity = 0.0 if np.isnan(mono_corr) else mono_corr
    else:
        monotonicity = 0.0

    result = LayeredBacktestResult(
        factor_name=factor_col,
        n_groups=n_groups,
        group_returns=group_returns,
        group_metrics=group_metrics,
        long_short_return=long_short,
        long_short_metrics=ls_metrics,
        monotonicity=monotonicity,
    )

    logger.info(
        f"分层回测 [{factor_col}]: {n_groups}组, "
        f"多空夏普={ls_metrics.get('sharpe_ratio', 0):.2f}, "
        f"单调性={monotonicity:.2f}"
    )
    return result
