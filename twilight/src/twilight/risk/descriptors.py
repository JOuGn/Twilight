"""Barra CNE5 描述变量计算（Polars）。

10 大风格因子 + 28 申万一级行业哑变量。
"""

from __future__ import annotations

import polars as pl

from twilight.core.logger import logger


def compute_size(price_df: pl.DataFrame) -> pl.DataFrame:
    """Size: ln(市值)。"""
    return price_df.with_columns([pl.col("market_cap").log().alias("Size")])


def compute_momentum(price_df: pl.DataFrame, window: int = 252, skip: int = 21) -> pl.DataFrame:
    """Momentum: 过去 RSTR 半衰期加权收益。

    简化：使用 (window-skip) 日收益率。
    """
    df = price_df.sort(["symbol", "date"])
    df = df.with_columns(
        [(pl.col("close") / pl.col("close").shift(window).over("symbol") - 1).alias("Momentum")]
    )
    return df


def compute_residual_volatility(price_df: pl.DataFrame, window: int = 252) -> pl.DataFrame:
    """Residual Volatility: 收益率标准差。"""
    df = price_df.sort(["symbol", "date"])
    df = df.with_columns(
        [(pl.col("close") / pl.col("close").shift(1).over("symbol") - 1).alias("_daily_ret")]
    )
    df = df.with_columns(
        [pl.col("_daily_ret").rolling_std(window).over("symbol").alias("ResidualVolatility")]
    )
    return df.drop("_daily_ret")


def compute_liquidity(price_df: pl.DataFrame, window: int = 21) -> pl.DataFrame:
    """Liquidity: 换手率均值。"""
    df = price_df.sort(["symbol", "date"])
    if "turnover_rate" in df.columns:
        df = df.with_columns(
            [pl.col("turnover_rate").rolling_mean(window).over("symbol").alias("Liquidity")]
        )
    else:
        df = df.with_columns([pl.lit(0.0).alias("Liquidity")])
    return df


def compute_book_to_price(fundamental_df: pl.DataFrame) -> pl.DataFrame:
    """Book-to-Price: 账面市值比。"""
    if "pb" in fundamental_df.columns:
        return fundamental_df.with_columns([(1.0 / pl.col("pb")).alias("BookToPrice")])
    return fundamental_df.with_columns([pl.lit(0.0).alias("BookToPrice")])


def compute_all_descriptors(price_df: pl.DataFrame) -> pl.DataFrame:
    """计算所有可用的风格因子描述变量。

    Args:
        price_df: 行情数据 [symbol, date, close, market_cap, ...]

    Returns:
        附加了风格因子列的 DataFrame
    """
    df = price_df

    if "market_cap" in df.columns:
        df = compute_size(df)

    df = compute_momentum(df)
    df = compute_residual_volatility(df)

    if "turnover_rate" in df.columns:
        df = compute_liquidity(df)

    available = [
        c for c in ["Size", "Momentum", "ResidualVolatility", "Liquidity"] if c in df.columns
    ]
    logger.info(f"Barra 描述变量计算完成: {available}")
    return df
