"""自研因子（超越 Qlib Alpha158）。

用于定义 Qlib 表达式无法直接表达的复杂因子。
"""

from __future__ import annotations

import polars as pl


def compute_industry_relative_strength(
    price_df: pl.DataFrame,
    industry_df: pl.DataFrame,
    window: int = 20,
) -> pl.DataFrame:
    """行业相对强度：个股收益 - 行业平均收益。

    Args:
        price_df: [symbol, date, close]
        industry_df: [symbol, industry]
        window: 回看窗口

    Returns:
        [symbol, date, industry_relative_strength]
    """
    df = price_df.sort(["symbol", "date"])
    df = df.with_columns(
        [(pl.col("close") / pl.col("close").shift(window).over("symbol") - 1).alias("_stock_ret")]
    )

    # 合并行业信息
    df = df.join(industry_df, on="symbol", how="left")

    # 行业平均收益
    df = df.with_columns(
        [pl.col("_stock_ret").mean().over(["date", "industry"]).alias("_industry_ret")]
    )

    df = df.with_columns(
        [(pl.col("_stock_ret") - pl.col("_industry_ret")).alias("industry_relative_strength")]
    )

    return df.drop(["_stock_ret", "_industry_ret"])


def compute_volume_price_divergence(
    price_df: pl.DataFrame,
    window: int = 20,
) -> pl.DataFrame:
    """量价背离：价格创新高但成交量未创新高。

    Returns:
        [symbol, date, vp_divergence]（正值=背离）
    """
    df = price_df.sort(["symbol", "date"])
    df = df.with_columns(
        [
            (pl.col("close") == pl.col("close").rolling_max(window).over("symbol"))
            .cast(pl.Float64)
            .alias("_price_high"),
            (pl.col("volume") == pl.col("volume").rolling_max(window).over("symbol"))
            .cast(pl.Float64)
            .alias("_volume_high"),
        ]
    )

    # 价格新高但量未新高 = 背离
    df = df.with_columns([(pl.col("_price_high") - pl.col("_volume_high")).alias("vp_divergence")])

    return df.drop(["_price_high", "_volume_high"])
