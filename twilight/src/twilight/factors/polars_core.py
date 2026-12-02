"""Polars-first calculation for daily OHLC factors.

The rolling windows are measured in trading rows (not calendar days). Every
window uses ``min_samples=window_size`` so an incomplete or null-containing
window produces NULL rather than a silently partial statistic.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import polars as pl

_ANNUALIZATION = 252
_SYMBOL = "symbol"
_DATE = "trade_date"


def _safe_div(numerator: pl.Expr, denominator: pl.Expr) -> pl.Expr:
    return (
        pl.when(denominator.is_not_null() & (denominator != 0))
        .then(numerator / denominator)
        .otherwise(None)
    )


def _positive(value: pl.Expr) -> pl.Expr:
    return value.is_not_null() & (value > 0)


def _log_ratio(numerator: pl.Expr, denominator: pl.Expr) -> pl.Expr:
    return (
        pl.when(_positive(numerator) & _positive(denominator))
        .then((numerator / denominator).log())
        .otherwise(None)
    )


def _shift(column: str, periods: int) -> pl.Expr:
    return pl.col(column).shift(periods).over(_SYMBOL, order_by=_DATE)


def _rolling_mean(expression: pl.Expr, window: int) -> pl.Expr:
    return expression.rolling_mean(
        window_size=window, min_samples=window
    ).over(_SYMBOL, order_by=_DATE)


def _rolling_std(expression: pl.Expr, window: int) -> pl.Expr:
    return expression.rolling_std(
        window_size=window, min_samples=window
    ).over(_SYMBOL, order_by=_DATE)


def _finite_sqrt(expression: pl.Expr, scale: float | int) -> pl.Expr:
    value = scale * expression
    return (
        pl.when(value.is_not_null() & value.is_finite() & (value >= 0))
        .then(value.sqrt())
        .otherwise(None)
    )


def _validate(frame: pl.DataFrame) -> pl.DataFrame:
    required = {"symbol", "trade_date"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Polars 因子输入缺少字段: {sorted(missing)}")
    sorted_frame = frame.with_columns(pl.col("trade_date").cast(pl.Date)).sort(
        [_SYMBOL, _DATE]
    )
    duplicates = (
        sorted_frame.group_by([_SYMBOL, _DATE])
        .len()
        .filter(pl.col("len") > 1)
        .height
    )
    if duplicates:
        raise ValueError(f"发现 {duplicates} 个重复的 (symbol, trade_date) 主键")
    return sorted_frame


def compute_polars_volatility(
    frame: pl.DataFrame,
    *,
    annualization: int = _ANNUALIZATION,
) -> pl.DataFrame:
    """Compute Yang-Zhang, Garman-Klass, Parkinson and close-to-close vol."""
    if annualization <= 0:
        raise ValueError("annualization 必须为正")
    required = {"open", "high", "low", "close"}
    sorted_frame = _validate(frame)
    missing = required - set(sorted_frame.columns)
    if missing:
        raise ValueError(f"波动率计算缺少 OHLC 字段: {sorted(missing)}")

    for column in sorted_frame.columns:
        if column not in {_SYMBOL, _DATE}:
            sorted_frame = sorted_frame.with_columns(
                pl.col(column).cast(pl.Float64, strict=False)
            )

    data = sorted_frame
    for window in (20, 60):
        daily_return = _safe_div(pl.col("close"), _shift("close", 1)) - 1
        overnight = _log_ratio(pl.col("open"), _shift("close", 1))
        open_close = _log_ratio(pl.col("close"), pl.col("open"))
        high_close = _log_ratio(pl.col("high"), pl.col("close"))
        high_open = _log_ratio(pl.col("high"), pl.col("open"))
        low_close = _log_ratio(pl.col("low"), pl.col("close"))
        low_open = _log_ratio(pl.col("low"), pl.col("open"))
        rogers_satchell = high_close * high_open + low_close * low_open
        k = 0.34 / (1.34 + (window + 1) / (window - 1))
        log_two = math.log(2)

        yz_variance = (
            _rolling_mean(overnight.pow(2), window)
            + k * _rolling_mean(open_close.pow(2), window)
            + (1 - k) * _rolling_mean(rogers_satchell, window)
        )
        gk_variance = 0.5 * _rolling_mean(
            _log_ratio(pl.col("high"), pl.col("low")).pow(2), window
        ) - (2 * log_two - 1) * _rolling_mean(open_close.pow(2), window)
        parkinson_variance = _rolling_mean(
            _log_ratio(pl.col("high"), pl.col("low")).pow(2), window
        ) / (4 * log_two)

        data = data.with_columns(
            _finite_sqrt(yz_variance, annualization).alias(f"vol_yz_{window}"),
            _finite_sqrt(gk_variance, annualization).alias(f"vol_gk_{window}"),
            _finite_sqrt(parkinson_variance, annualization).alias(
                f"vol_park_{window}"
            ),
            _rolling_std(daily_return, window)
            .mul(math.sqrt(annualization))
            .alias(f"vol_{window}"),
        )
    return data


def compute_polars_factors(
    frame: pl.DataFrame,
    factor_names: Iterable[str],
    *,
    derive: bool = True,
) -> pl.DataFrame:
    """Compute supported OHLC factors, returning one wide row per symbol/date."""
    requested = [name.upper() for name in dict.fromkeys(factor_names)]
    unsupported = [name for name in requested if not is_polars_supported(name)]
    if unsupported:
        raise ValueError(f"Polars 引擎暂不支持因子: {unsupported}")

    required: set[str] = set()
    for name in requested:
        required.update(_REQUIRED_FIELDS[name])
    missing = {"symbol", *required} - set(frame.columns)
    if missing:
        raise ValueError(f"Polars 因子输入缺少字段: {sorted(missing)}")

    data = frame
    price_names = {name for name in requested if name in _PRICE_FACTORS}
    if price_names:
        data = compute_polars_volatility(data)
    for name in requested:
        if name in _PRICE_FACTORS:
            continue
        data = _compute_simple_factor(data, name)

    value_names = [name.lower() for name in requested]
    if derive and {"VOL_YZ_20", "VOL_YZ_60"} <= set(requested):
        from twilight.factors.volatility import derive_volatility_wide

        derived = derive_volatility_wide(data).select(
            _SYMBOL,
            _DATE,
            "vol_yz_60_20_ratio",
            "vol_yz_20_change_5d",
            "vol_yz_20_change_20d",
            "vol_yz_20_pct_5y",
        )
        data = data.join(derived, on=[_SYMBOL, _DATE], how="left")
        value_names += [
            "vol_yz_60_20_ratio",
            "vol_yz_20_change_5d",
            "vol_yz_20_change_20d",
            "vol_yz_20_pct_5y",
        ]

    output = data
    for column in set(value_names):
        if column in output.columns:
            output = output.with_columns(
                pl.when(pl.col(column).is_finite())
                .then(pl.col(column))
                .otherwise(None)
                .alias(column)
            )
    return output


_REQUIRED_FIELDS: dict[str, set[str]] = {
    "MOM_20": {"close"},
    "MOM_60": {"close"},
    "MOM_120": {"close"},
    "VOL_20": {"open", "high", "low", "close"},
    "VOL_60": {"open", "high", "low", "close"},
    "VOL_YZ_20": {"open", "high", "low", "close"},
    "VOL_YZ_60": {"open", "high", "low", "close"},
    "VOL_GK_20": {"open", "high", "low", "close"},
    "VOL_GK_60": {"open", "high", "low", "close"},
    "VOL_PARK_20": {"open", "high", "low", "close"},
    "VOL_PARK_60": {"open", "high", "low", "close"},
    "TURNOVER_20": {"volume", "float_share"},
    "AMIHUD": {"close", "amount"},
    "LN_CAP": {"market_cap"},
}
_PRICE_FACTORS = {
    "VOL_20",
    "VOL_60",
    "VOL_YZ_20",
    "VOL_YZ_60",
    "VOL_GK_20",
    "VOL_GK_60",
    "VOL_PARK_20",
    "VOL_PARK_60",
}


def is_polars_supported(factor_name: str) -> bool:
    return factor_name.upper() in _REQUIRED_FIELDS


def _compute_simple_factor(frame: pl.DataFrame, name: str) -> pl.DataFrame:
    upper = name.upper()
    if upper.startswith("MOM_"):
        window = int(upper.removeprefix("MOM_"))
        if window <= 0:
            raise ValueError("动量窗口必须为正")
        expression = _safe_div(pl.col("close"), _shift("close", window)) - 1
    elif upper == "TURNOVER_20":
        expression = _rolling_mean(
            _safe_div(pl.col("volume"), pl.col("float_share")), 20
        )
    elif upper == "AMIHUD":
        daily_return = _safe_div(pl.col("close"), _shift("close", 1)) - 1
        expression = _rolling_mean(
            _safe_div(daily_return.abs(), pl.col("amount")), 20
        )
    elif upper == "LN_CAP":
        expression = (
            pl.when(_positive(pl.col("market_cap")))
            .then(pl.col("market_cap").log())
            .otherwise(None)
        )
    else:
        raise ValueError(f"Polars 引擎暂不支持因子: {upper}")
    column = upper.lower()
    return frame.with_columns(
        pl.when(expression.is_finite())
        .then(expression)
        .otherwise(None)
        .alias(column)
    )


__all__ = [
    "compute_polars_factors",
    "compute_polars_volatility",
    "is_polars_supported",
]
