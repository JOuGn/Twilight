"""权重计算（等权、市值加权、因子得分加权）。"""

from __future__ import annotations


def equal_weight(symbols: list[str]) -> dict[str, float]:
    """等权。"""
    w = 1.0 / len(symbols) if symbols else 0.0
    return {s: w for s in symbols}


def market_cap_weight(market_caps: dict[str, float]) -> dict[str, float]:
    """市值加权。"""
    total = sum(market_caps.values())
    if total == 0:
        return equal_weight(list(market_caps.keys()))
    return {s: cap / total for s, cap in market_caps.items()}


def score_weight(scores: dict[str, float], min_score: float = 0.0) -> dict[str, float]:
    """因子得分加权（得分越高权重越大）。

    Args:
        scores: {symbol: score}
        min_score: 最低分数阈值（低于此分数不入选）
    """
    filtered = {s: max(v, 0) for s, v in scores.items() if v > min_score}
    total = sum(filtered.values())
    if total == 0:
        return equal_weight(list(filtered.keys()))
    return {s: v / total for s, v in filtered.items()}


def inverse_vol_weight(volatilities: dict[str, float]) -> dict[str, float]:
    """波动率倒数加权（低波动高权重）。"""
    inv_vol = {s: 1.0 / v if v > 0 else 0.0 for s, v in volatilities.items()}
    total = sum(inv_vol.values())
    if total == 0:
        return equal_weight(list(volatilities.keys()))
    return {s: v / total for s, v in inv_vol.items()}
