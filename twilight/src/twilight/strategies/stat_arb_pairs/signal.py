"""统计套利信号格式化。"""

from __future__ import annotations

from datetime import date

from twilight.core.types import Signal, SignalDirection


def format_pair_signal(
    pair: tuple[str, str],
    zscore: float,
    run_date: date,
    entry_zscore: float = 2.0,
    exit_zscore: float = 0.5,
) -> Signal | None:
    """根据价差 Z-Score 生成配对交易信号。

    Args:
        pair: (symbol_a, symbol_b)
        zscore: 当前价差 Z-Score
        run_date: 日期
        entry_zscore: 开仓阈值
        exit_zscore: 平仓阈值

    Returns:
        Signal 或 None（无信号）
    """
    symbol_a, symbol_b = pair

    if abs(zscore) >= entry_zscore:
        # 开仓：价差过大，做空价差
        direction_a = SignalDirection.SHORT if zscore > 0 else SignalDirection.LONG

        return Signal(
            symbol=f"{symbol_a}/{symbol_b}",
            date=run_date,
            score=abs(zscore),
            weight=0.5,
            direction=direction_a,
            strategy="stat_arb_pairs",
            metadata={"zscore": zscore, "action": "open", "leg_a": symbol_a, "leg_b": symbol_b},
        )

    return None
