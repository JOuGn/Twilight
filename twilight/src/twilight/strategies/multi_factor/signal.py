"""多因子策略信号格式化。"""

from __future__ import annotations

from datetime import date

import polars as pl

from twilight.core.types import Signal, SignalBatch, SignalDirection


def format_multi_factor_signals(
    scores_df: pl.DataFrame,
    run_date: date,
    top_n: int = 20,
) -> SignalBatch:
    """将多因子打分结果格式化为信号批次。

    Args:
        scores_df: [symbol, date, score]
        run_date: 信号日期
        top_n: 取前 N 只
    """
    df = scores_df.sort("score", descending=True).head(top_n)

    # 归一化权重
    total = df["score"].sum()
    signals = []
    for row in df.iter_rows(named=True):
        weight = row["score"] / total if total > 0 else 1.0 / top_n
        signals.append(
            Signal(
                symbol=row["symbol"],
                date=run_date,
                score=row["score"],
                weight=weight,
                direction=SignalDirection.LONG,
                strategy="multi_factor",
            )
        )

    return SignalBatch(strategy="multi_factor", date=run_date, signals=signals)
