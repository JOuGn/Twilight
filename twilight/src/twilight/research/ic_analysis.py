"""IC/IR 分析：因子有效性检验。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from twilight.core.logger import logger


@dataclass
class ICResult:
    """IC 分析结果。"""

    factor_name: str
    ic_mean: float
    ic_std: float
    ir: float  # IC_mean / IC_std
    ic_positive_rate: float  # IC > 0 的比例
    ic_series: list[float]  # 逐期 IC 序列
    turnover: float  # 因子换手率


def compute_ic(
    factor_df: pl.DataFrame,
    return_df: pl.DataFrame,
    factor_col: str,
    method: str = "rank",
) -> ICResult:
    """计算因子 IC（Information Coefficient）。

    Args:
        factor_df: 因子值 [symbol, date, {factor_col}]
        return_df: 下期收益率 [symbol, date, forward_return]
        factor_col: 因子列名
        method: "rank"(Rank IC) 或 "normal"(Pearson IC)

    Returns:
        ICResult
    """
    # 合并因子和收益
    merged = factor_df.join(return_df, on=["symbol", "date"], how="inner")

    # 按日期分组计算截面相关系数
    ic_list: list[float] = []
    dates = merged["date"].unique().sort().to_list()

    for dt in dates:
        cross_section = merged.filter(pl.col("date") == dt)
        if cross_section.height < 10:
            continue

        x = cross_section[factor_col].to_numpy()
        y = cross_section["forward_return"].to_numpy()

        # 去除 NaN
        mask = ~(np.isnan(x) | np.isnan(y))
        x, y = x[mask], y[mask]

        if len(x) < 10:
            continue

        if method == "rank":
            from scipy.stats import spearmanr

            statistic = spearmanr(x, y)[0]
        else:
            statistic = np.corrcoef(x, y)[0, 1]

        corr = float(np.asarray(statistic))
        if not np.isnan(corr):
            ic_list.append(corr)

    ic_array = np.array(ic_list)
    ic_mean = float(np.mean(ic_array)) if len(ic_array) > 0 else 0.0
    ic_std = float(np.std(ic_array)) if len(ic_array) > 0 else 1.0
    ir = ic_mean / ic_std if ic_std > 0 else 0.0
    positive_rate = float(np.mean(ic_array > 0)) if len(ic_array) > 0 else 0.0

    result = ICResult(
        factor_name=factor_col,
        ic_mean=ic_mean,
        ic_std=ic_std,
        ir=ir,
        ic_positive_rate=positive_rate,
        ic_series=ic_list,
        turnover=0.0,  # 由 turnover 模块单独计算
    )

    logger.info(
        f"IC分析 [{factor_col}]: mean={ic_mean:.4f}, IR={ir:.4f}, 正比例={positive_rate:.1%}"
    )
    return result


def compute_forward_return(
    price_df: pl.DataFrame,
    periods: int = 1,
) -> pl.DataFrame:
    """计算前向收益率。

    Args:
        price_df: 价格数据 [symbol, date, close]
        periods: 前向周期数

    Returns:
        [symbol, date, forward_return]
    """
    df = price_df.sort(["symbol", "date"])
    df = df.with_columns(
        [
            (pl.col("close").shift(-periods).over("symbol") / pl.col("close") - 1).alias(
                "forward_return"
            )
        ]
    )
    return df.select(["symbol", "date", "forward_return"]).drop_nulls()
