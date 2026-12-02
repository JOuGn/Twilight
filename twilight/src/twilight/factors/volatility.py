"""Polars volatility post-processing and Qlib expression compatibility."""

from __future__ import annotations

import polars as pl

_DEFAULT_ANNUALIZATION = 252
_DEFAULT_HISTORY_WINDOW = 1260
_DEFAULT_MIN_SAMPLES = 252


def close_to_close_expression(window: int, annualization: int = _DEFAULT_ANNUALIZATION) -> str:
    if window < 2 or annualization <= 0:
        raise ValueError("窗口和年化天数必须为正")
    return f"Power({annualization}, 0.5) * Std($close / Ref($close, 1) - 1, {window})"


def parkinson_expression(window: int, annualization: int = _DEFAULT_ANNUALIZATION) -> str:
    if window < 2 or annualization <= 0:
        raise ValueError("窗口和年化天数必须为正")
    daily_variance = "Power(Log($high / $low), 2) / (4 * Log(2))"
    return f"Power({annualization} * Mean({daily_variance}, {window}), 0.5)"


def garman_klass_expression(window: int, annualization: int = _DEFAULT_ANNUALIZATION) -> str:
    if window < 2 or annualization <= 0:
        raise ValueError("窗口和年化天数必须为正")
    daily_variance = (
        "0.5 * Power(Log($high / $low), 2) "
        "- (2 * Log(2) - 1) * Power(Log($close / $open), 2)"
    )
    return f"Power({annualization} * Mean({daily_variance}, {window}), 0.5)"


def yang_zhang_expression(window: int, annualization: int = _DEFAULT_ANNUALIZATION) -> str:
    if window < 3 or annualization <= 0:
        raise ValueError("Yang-Zhang 窗口至少为 3")
    k = f"(0.34 / (1.34 + ({window} + 1) / ({window} - 1)))"
    overnight = "Log($open / Ref($close, 1))"
    open_close = "Log($close / $open)"
    rogers_satchell = (
        "Log($high / $close) * Log($high / $open) "
        "+ Log($low / $close) * Log($low / $open)"
    )
    variance = (
        f"Mean(Power({overnight}, 2), {window}) "
        f"+ {k} * Mean(Power({open_close}, 2), {window}) "
        f"+ (1 - {k}) * Mean({rogers_satchell}, {window})"
    )
    return f"Power({annualization} * ({variance}), 0.5)"


def _safe_div(numerator: pl.Expr, denominator: pl.Expr) -> pl.Expr:
    return (
        pl.when(denominator.is_not_null() & (denominator != 0))
        .then(numerator / denominator)
        .otherwise(None)
    )


def derive_volatility_wide(
    frame: pl.DataFrame,
    *,
    history_window: int = _DEFAULT_HISTORY_WINDOW,
    min_samples: int = _DEFAULT_MIN_SAMPLES,
) -> pl.DataFrame:
    """Return the key columns plus derived volatility columns."""
    required = {"symbol", "trade_date", "vol_yz_20", "vol_yz_60"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"缺少波动率字段: {sorted(missing)}")
    if history_window < min_samples or min_samples <= 0:
        raise ValueError("历史窗口必须不小于最小样本数")

    sorted_frame = frame.select(
        "symbol", "trade_date", "vol_yz_20", "vol_yz_60"
    ).with_columns(pl.col("trade_date").cast(pl.Date)).sort(["symbol", "trade_date"])
    duplicates = (
        sorted_frame.group_by(["symbol", "trade_date"])
        .len()
        .filter(pl.col("len") > 1)
        .height
    )
    if duplicates:
        raise ValueError(f"发现 {duplicates} 个重复的 (symbol, trade_date) 主键")
    def over_symbol(expression: pl.Expr) -> pl.Expr:
        return expression.over("symbol", order_by="trade_date")

    derived = sorted_frame.with_columns(
        _safe_div(pl.col("vol_yz_60"), pl.col("vol_yz_20")).alias(
            "vol_yz_60_20_ratio"
        ),
        (
            _safe_div(
                pl.col("vol_yz_20"),
                over_symbol(pl.col("vol_yz_20").shift(5)),
            )
            - 1
        ).alias("vol_yz_20_change_5d"),
        (
            _safe_div(
                pl.col("vol_yz_20"),
                over_symbol(pl.col("vol_yz_20").shift(20)),
            )
            - 1
        ).alias("vol_yz_20_change_20d"),
    )
    valid_count = over_symbol(
        pl.col("vol_yz_20")
        .is_not_null()
        .cast(pl.UInt32)
        .rolling_sum(window_size=history_window, min_samples=min_samples)
    )
    rank = over_symbol(
        pl.col("vol_yz_20").rolling_rank(
            window_size=history_window, min_samples=min_samples
        )
    )
    derived = derived.with_columns(
        _safe_div(rank, valid_count).alias("vol_yz_20_pct_5y")
    )
    return derived.with_columns(
        pl.when(pl.col("vol_yz_20_pct_5y").is_finite())
        .then(pl.col("vol_yz_20_pct_5y"))
        .otherwise(None)
        .alias("vol_yz_20_pct_5y")
    )


def derive_volatility_features(
    frame: pl.DataFrame,
    *,
    history_window: int = _DEFAULT_HISTORY_WINDOW,
    min_samples: int = _DEFAULT_MIN_SAMPLES,
    factor_version: str = "v1",
) -> pl.DataFrame:
    """Derive ratio, change rates, and trailing percentile from base volatilities."""
    derived = derive_volatility_wide(
        frame, history_window=history_window, min_samples=min_samples
    )
    return derived.unpivot(
        index=["symbol", "trade_date"],
        on=[
            "vol_yz_60_20_ratio",
            "vol_yz_20_change_5d",
            "vol_yz_20_change_20d",
            "vol_yz_20_pct_5y",
        ],
        variable_name="factor_name",
        value_name="value",
    ).with_columns(pl.lit(factor_version).alias("factor_version"))


__all__ = [
    "close_to_close_expression",
    "derive_volatility_features",
    "derive_volatility_wide",
    "garman_klass_expression",
    "parkinson_expression",
    "yang_zhang_expression",
]
