"""缺失值处理。"""

from __future__ import annotations

from typing import Any

import polars as pl

from twilight.core.logger import logger


def report_missing(df: pl.DataFrame) -> dict[str, Any]:
    """生成缺失值报告。"""
    total_cells = df.height * df.width
    null_counts = df.null_count()
    total_nulls = sum(null_counts.to_dicts()[0].values())

    per_column = {}
    for col_name in df.columns:
        col_nulls = null_counts[col_name][0]
        per_column[col_name] = {
            "nulls": col_nulls,
            "rate": col_nulls / df.height if df.height > 0 else 0.0,
        }

    return {
        "total_rows": df.height,
        "total_nulls": total_nulls,
        "total_missing_rate": total_nulls / total_cells if total_cells > 0 else 0.0,
        "per_column": per_column,
    }


def fill_missing(df: pl.DataFrame, method: str = "forward") -> pl.DataFrame:
    """填充缺失值。

    Args:
        df: 输入数据（需含 symbol, date 列）
        method: 填充方法
            - "forward": 前向填充（按 symbol 分组）
            - "drop": 删除含缺失值的行
    """
    if method == "drop":
        before = df.height
        df = df.drop_nulls()
        logger.debug(f"缺失值处理(drop): 移除 {before - df.height} 行")
        return df

    # 前向填充：按 symbol 分组，按 date 排序
    numeric_cols = [
        c for c in df.columns
        if c not in ("symbol", "date") and df[c].dtype.is_numeric()
    ]

    df = df.sort(["symbol", "date"])
    df = df.with_columns([
        pl.col(c).forward_fill().over("symbol") for c in numeric_cols
    ])

    # 前向填充后仍有 null 的（首行），用后向填充
    df = df.with_columns([
        pl.col(c).backward_fill().over("symbol") for c in numeric_cols
    ])

    return df
