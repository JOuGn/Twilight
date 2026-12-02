"""横截面标准化/去极值（Polars）。"""

from __future__ import annotations

import polars as pl

from twilight.core.logger import logger


def winsorize_mad(df: pl.DataFrame, cols: list[str], n: float = 3.0) -> pl.DataFrame:
    """MAD 去极值（按日期横截面）。

    将超过 median ± n * 1.4826 * MAD 的值截断。
    """
    for col in cols:
        if col not in df.columns:
            continue
        df = df.with_columns(
            [
                pl.col(col).median().over("date").alias(f"_{col}_median"),
                (pl.col(col) - pl.col(col).median().over("date"))
                .abs()
                .median()
                .over("date")
                .alias(f"_{col}_mad"),
            ]
        )
        upper = pl.col(f"_{col}_median") + n * 1.4826 * pl.col(f"_{col}_mad")
        lower = pl.col(f"_{col}_median") - n * 1.4826 * pl.col(f"_{col}_mad")
        df = df.with_columns([pl.col(col).clip(lower, upper).alias(col)])
        df = df.drop([f"_{col}_median", f"_{col}_mad"])

    return df


def standardize_zscore(df: pl.DataFrame, cols: list[str]) -> pl.DataFrame:
    """Z-Score 标准化（按日期横截面）。

    (x - mean) / std
    """
    for col in cols:
        if col not in df.columns:
            continue
        df = df.with_columns(
            [
                (
                    (pl.col(col) - pl.col(col).mean().over("date")) / pl.col(col).std().over("date")
                ).alias(col)
            ]
        )

    return df


def neutralize_industry(
    df: pl.DataFrame, factor_cols: list[str], industry_col: str = "industry"
) -> pl.DataFrame:
    """行业中性化（回归残差法）。

    对每个因子，按日期截面回归行业哑变量，取残差。
    简化实现：减去行业内均值。
    """
    if industry_col not in df.columns:
        logger.warning(f"无 {industry_col} 列，跳过行业中性化")
        return df

    for col in factor_cols:
        if col not in df.columns:
            continue
        df = df.with_columns(
            [(pl.col(col) - pl.col(col).mean().over(["date", industry_col])).alias(col)]
        )

    return df


def preprocess_factors(
    df: pl.DataFrame,
    factor_cols: list[str],
    winsorize: bool = True,
    standardize: bool = True,
    neutralize: bool = False,
) -> pl.DataFrame:
    """因子预处理流水线：去极值 → 标准化 → (行业中性化)。"""
    if winsorize:
        df = winsorize_mad(df, factor_cols)
    if standardize:
        df = standardize_zscore(df, factor_cols)
    if neutralize:
        df = neutralize_industry(df, factor_cols)

    logger.debug(f"因子预处理完成: {factor_cols}")
    return df
