"""回测指标计算。"""

from __future__ import annotations

import numpy as np


def compute_metrics(
    returns: np.ndarray,
    strategy: str = "",
    periods_per_year: int = 252,
) -> dict[str, float]:
    """计算回测核心指标。

    Args:
        returns: 日收益率序列
        strategy: 策略名称
        periods_per_year: 年化因子

    Returns:
        指标字典
    """
    if len(returns) == 0:
        return {"total_return": 0, "sharpe_ratio": 0, "max_drawdown": 0}

    # 累计净值
    nav = np.cumprod(1 + returns)
    total_return = float(nav[-1] - 1)

    # 年化收益
    n_periods = len(returns)
    annual_return = float((1 + total_return) ** (periods_per_year / n_periods) - 1)

    # 夏普比率（无风险利率=0）
    ret_mean = np.mean(returns)
    ret_std = np.std(returns, ddof=1)
    sharpe = float(ret_mean / ret_std * np.sqrt(periods_per_year)) if ret_std > 0 else 0.0

    # 最大回撤
    peak = np.maximum.accumulate(nav)
    drawdown = (nav - peak) / peak
    max_dd = float(np.min(drawdown))

    # Calmar 比率
    calmar = float(annual_return / abs(max_dd)) if max_dd != 0 else 0.0

    # 年化波动率
    annual_vol = float(ret_std * np.sqrt(periods_per_year))

    return {
        "total_return": total_return,
        "annual_return": annual_return,
        "annual_volatility": annual_vol,
        "sharpe_ratio": sharpe,
        "max_drawdown": max_dd,
        "calmar_ratio": calmar,
    }
