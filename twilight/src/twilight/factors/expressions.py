"""因子计算：基于 Qlib 表达式引擎。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

from twilight.core.logger import logger
from twilight.factors.registry import get_registry


def compute_factors(
    symbols: Sequence[str],
    factor_names: Sequence[str],
    start_date: date,
    end_date: date,
) -> pl.DataFrame:
    """计算指定因子值。

    Args:
        symbols: 股票代码列表
        factor_names: 因子名称列表（必须在注册表中）
        start_date: 起始日期
        end_date: 结束日期

    Returns:
        DataFrame: [symbol, date, {factor_name_1}, {factor_name_2}, ...]
    """
    from qlib.data import D

    registry = get_registry()
    factors = registry.get_many(list(factor_names))

    # 构建 Qlib 表达式
    fields = [f.expression for f in factors]
    names = [f.name for f in factors]

    df = D.features(
        instruments=list(symbols),
        fields=fields,
        start_time=start_date.isoformat(),
        end_time=end_date.isoformat(),
        freq="day",
    )

    # Qlib returns pandas; convert once at the boundary, then normalize order.
    result = pl.from_pandas(df.reset_index())
    value_cols = [c for c in df.columns if c not in ("instrument", "datetime")]
    if len(value_cols) != len(names):
        raise ValueError(
            f"因子列数不匹配: Qlib 返回 {len(value_cols)} 列, 请求 {len(names)} 个因子"
        )
    rename_map = {"instrument": "symbol", "datetime": "date"}
    rename_map.update(dict(zip(value_cols, names)))
    result = result.rename(rename_map)
    result = result.with_columns(pl.col("date").cast(pl.Date, strict=True))
    duplicate_keys = (
        result.group_by(["symbol", "date"])
        .len()
        .filter(pl.col("len") > 1)
        .height
    )
    if duplicate_keys:
        raise ValueError(f"Qlib 返回 {duplicate_keys} 个重复的 (symbol, date) 主键")
    result = result.sort(["symbol", "date"])

    logger.info(
        f"因子计算完成: {len(factor_names)} 个因子, {len(symbols)} 只股票, {result.height} 行"
    )
    return result


def compute_single_factor(
    symbols: Sequence[str],
    factor_name: str,
    start_date: date,
    end_date: date,
) -> pl.DataFrame:
    """计算单个因子（便捷方法）。"""
    return compute_factors(symbols, [factor_name], start_date, end_date)
