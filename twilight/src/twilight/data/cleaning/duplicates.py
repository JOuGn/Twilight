"""重复数据检测与移除。"""

from __future__ import annotations

import polars as pl

from twilight.core.logger import logger


def remove_duplicates(df: pl.DataFrame, subset: list[str] | None = None) -> pl.DataFrame:
    """移除重复行。

    Args:
        df: 输入数据
        subset: 判断重复的列（默认 symbol + date）
    """
    if subset is None:
        subset = ["symbol", "date"]

    before = df.height
    df = df.unique(subset=subset, keep="last")
    removed = before - df.height

    if removed > 0:
        logger.debug(f"去重: 移除 {removed} 行 (基于 {subset})")

    return df
