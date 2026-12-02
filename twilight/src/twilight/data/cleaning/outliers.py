"""异常值检测：涨跌停、价格跳空。"""

from __future__ import annotations

import polars as pl


def detect_limit_moves(df: pl.DataFrame) -> pl.DataFrame:
    """标记涨跌停（A股 ±10%，ST ±5%，科创/创业板 ±20%）。

    新增列: is_limit_up, is_limit_down
    """
    df = df.with_columns([
        (pl.col("close") / pl.col("close").shift(1).over("symbol") - 1)
        .alias("_ret")
    ])

    # 简化：统一用 ±9.8% 判断（考虑四舍五入）
    df = df.with_columns([
        (pl.col("_ret") >= 0.098).alias("is_limit_up"),
        (pl.col("_ret") <= -0.098).alias("is_limit_down"),
    ]).drop("_ret")

    return df


def detect_price_jumps(df: pl.DataFrame, threshold: float = 0.2) -> pl.DataFrame:
    """标记价格跳空（日内振幅异常）。

    新增列: is_price_jump
    """
    df = df.with_columns([
        ((pl.col("high") - pl.col("low")) / pl.col("close").shift(1).over("symbol"))
        .alias("_amplitude")
    ])

    df = df.with_columns([
        (pl.col("_amplitude") > threshold).alias("is_price_jump"),
    ]).drop("_amplitude")

    return df
