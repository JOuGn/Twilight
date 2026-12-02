"""信号生成：模型预测 → 综合信号。"""

from __future__ import annotations

from datetime import date

import polars as pl

from twilight.core.logger import logger
from twilight.core.types import Signal, SignalBatch, SignalDirection


def generate_signals(
    scores_df: pl.DataFrame,
    strategy_name: str,
    run_date: date,
    top_n: int = 20,
    threshold: float = 0.0,
) -> SignalBatch:
    """从打分结果生成交易信号。

    Args:
        scores_df: [symbol, score, weight]（已排序）
        strategy_name: 策略名称
        run_date: 信号日期
        top_n: 取前 N 只
        threshold: 最低分数阈值

    Returns:
        SignalBatch
    """
    # 过滤 + 排序
    df = scores_df.filter(pl.col("score") > threshold)
    df = df.sort("score", descending=True).head(top_n)

    # 归一化权重
    total_score = df["score"].sum()
    if total_score > 0:
        df = df.with_columns([(pl.col("score") / total_score).alias("weight")])

    signals = []
    for row in df.iter_rows(named=True):
        signals.append(
            Signal(
                symbol=row["symbol"],
                date=run_date,
                score=row["score"],
                weight=row.get("weight", 1.0 / len(signals)),
                direction=SignalDirection.LONG,
                strategy=strategy_name,
            )
        )

    batch = SignalBatch(
        strategy=strategy_name,
        date=run_date,
        signals=signals,
        metadata={"top_n": top_n, "threshold": threshold},
    )

    logger.info(f"信号生成: {strategy_name}, {len(signals)} 只, 日期={run_date}")
    return batch
