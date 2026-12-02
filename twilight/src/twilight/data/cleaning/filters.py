"""股票池过滤：ST、退市、次新股。"""

from __future__ import annotations

import polars as pl

from twilight.core.logger import logger


def filter_stock_pool(
    df: pl.DataFrame,
    exclude_st: bool = True,
    exclude_new_days: int = 60,
) -> pl.DataFrame:
    """过滤不合格股票。

    Args:
        df: 行情数据（需含 symbol 列）
        exclude_st: 是否排除 ST 股（通过 symbol 名称判断，需外部提供）
        exclude_new_days: 排除上市不满 N 天的股票（需 ipo_date 列）

    Note:
        ST 判断需要股票名称数据，此处预留接口。
        次新股判断需要 ipo_date 列，若不存在则跳过。
    """
    before = df.height

    # 次新股过滤（如果有 ipo_date 列）
    if exclude_new_days > 0 and "ipo_date" in df.columns:
        df = df.with_columns([
            (pl.col("date") - pl.col("ipo_date")).dt.total_days().alias("_listing_days")
        ])
        df = df.filter(pl.col("_listing_days") >= exclude_new_days)
        df = df.drop("_listing_days")

    # ST 过滤（如果有 is_st 列）
    if exclude_st and "is_st" in df.columns:
        df = df.filter(~pl.col("is_st"))

    removed = before - df.height
    if removed > 0:
        logger.debug(f"股票池过滤: 移除 {removed} 行")

    return df
