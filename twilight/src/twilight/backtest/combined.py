"""组合因子回测（Qlib 流水线集成）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import polars as pl

from twilight.backtest.costs import compute_portfolio_cost, get_cost_config
from twilight.backtest.metrics import compute_metrics
from twilight.core.logger import logger
from twilight.core.types import CostConfig


@dataclass
class CombinedBacktestResult:
    """组合回测结果。"""

    strategy: str
    start_date: date
    end_date: date
    nav_series: list[float] = field(default_factory=list)
    returns: list[float] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    turnover_series: list[float] = field(default_factory=list)
    cost_config: str = ""


def run_combined_backtest(
    weights_df: pl.DataFrame,
    return_df: pl.DataFrame,
    strategy: str = "combined",
    cost_config: CostConfig | None = None,
    capital: float = 100_000.0,
) -> CombinedBacktestResult:
    """组合因子回测。

    Args:
        weights_df: [symbol, date, weight] 每期持仓权重
        return_df: [symbol, date, forward_return] 下期收益
        strategy: 策略名称
        cost_config: 交易成本配置
        capital: 初始资金

    Returns:
        CombinedBacktestResult
    """
    if cost_config is None:
        cost_config = get_cost_config()

    # 合并权重和收益
    merged = weights_df.join(return_df, on=["symbol", "date"], how="inner")
    dates = merged["date"].unique().sort().to_list()

    nav_series = [1.0]
    returns_list: list[float] = []
    turnover_series: list[float] = []
    prev_weights: dict[str, float] = {}

    for dt in dates:
        cs = merged.filter(pl.col("date") == dt)

        # 组合收益 = sum(weight * return)
        portfolio_ret = float((cs["weight"] * cs["forward_return"]).sum())

        # 换手率
        current_weights = dict(zip(cs["symbol"].to_list(), cs["weight"].to_list()))
        all_symbols = set(list(prev_weights.keys()) + list(current_weights.keys()))
        turnover = (
            sum(abs(current_weights.get(s, 0) - prev_weights.get(s, 0)) for s in all_symbols) / 2
        )
        turnover_series.append(turnover)

        # 扣除交易成本
        cost = compute_portfolio_cost(turnover, capital * nav_series[-1], cost_config)
        cost_rate = cost / (capital * nav_series[-1]) if nav_series[-1] > 0 else 0

        net_ret = portfolio_ret - cost_rate
        returns_list.append(net_ret)
        nav_series.append(nav_series[-1] * (1 + net_ret))
        prev_weights = current_weights

    # 计算指标
    metrics = compute_metrics(np.array(returns_list), strategy)

    result = CombinedBacktestResult(
        strategy=strategy,
        start_date=dates[0] if dates else date.today(),
        end_date=dates[-1] if dates else date.today(),
        nav_series=nav_series,
        returns=returns_list,
        metrics=metrics,
        turnover_series=turnover_series,
        cost_config=cost_config.broker,
    )

    logger.info(
        f"组合回测 [{strategy}]: 夏普={metrics.get('sharpe_ratio', 0):.2f}, "
        f"最大回撤={metrics.get('max_drawdown', 0):.2%}, "
        f"年化={metrics.get('annual_return', 0):.2%}"
    )
    return result
