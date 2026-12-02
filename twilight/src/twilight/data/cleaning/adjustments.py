"""复权、分红、拆股调整。"""

from __future__ import annotations

import polars as pl

from twilight.core.logger import logger


def apply_forward_adjust(df: pl.DataFrame, factor_col: str = "factor") -> pl.DataFrame:
    """前复权处理。

    使用 Qlib 提供的复权因子进行前复权。
    复权后价格 = 原始价格 * 复权因子 / 最新复权因子
    """
    if factor_col not in df.columns:
        logger.warning("无复权因子列，跳过复权")
        return df

    price_cols = ["open", "high", "low", "close"]
    existing_cols = [c for c in price_cols if c in df.columns]

    if not existing_cols:
        return df

    # 按 symbol 分组，用最新复权因子归一化
    df = df.sort(["symbol", "date"])
    df = df.with_columns([
        (pl.col(factor_col) / pl.col(factor_col).last().over("symbol"))
        .alias("_adj_factor")
    ])

    df = df.with_columns([
        (pl.col(c) * pl.col("_adj_factor")).alias(c) for c in existing_cols
    ])

    df = df.drop("_adj_factor")
    logger.debug(f"前复权完成: {existing_cols}")
    return df


def detect_dividend_events(df: pl.DataFrame) -> pl.DataFrame:
    """检测分红/拆股事件（价格跳变）。

    新增列: has_corporate_event
    """
    df = df.sort(["symbol", "date"])
    df = df.with_columns([
        (pl.col("close") / pl.col("close").shift(1).over("symbol"))
        .alias("_price_ratio")
    ])

    # 价格比率异常（>1.5 或 <0.5）可能是分红/拆股
    df = df.with_columns([
        ((pl.col("_price_ratio") > 1.5) | (pl.col("_price_ratio") < 0.5))
        .alias("has_corporate_event")
    ])

    df = df.drop("_price_ratio")
    return df
