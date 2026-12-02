"""QualityChecker 各条规则的计数与严重级。"""

from __future__ import annotations

from datetime import date

import polars as pl

from twilight.data.quality.checks import QualityChecker


def _df(**overrides: object) -> pl.DataFrame:
    base: dict[str, object] = {
        "symbol": ["SH600000", "SH600000"],
        "date": [date(2024, 1, 2), date(2024, 1, 3)],
        "open": [10.0, 10.1],
        "high": [10.5, 10.6],
        "low": [9.8, 9.9],
        "close": [10.2, 10.3],
        "volume": [1000, 1100],
    }
    base.update(overrides)
    return pl.DataFrame(base)


def _by_name(df: pl.DataFrame) -> dict[str, dict[str, object]]:
    return {r["name"]: r for r in QualityChecker(df).run_all()}


def test_missing_high_column_is_critical() -> None:
    result = _by_name(_df().drop("high"))["ohlc_consistency"]

    assert result["passed"] is False
    assert result["severity"] == "critical"
    assert "high" in str(result["message"])


def test_ohlc_violation_counts_rows() -> None:
    result = _by_name(_df(high=[9.0, 10.6]))["ohlc_consistency"]

    assert result["passed"] is False
    assert result["count"] == 1


def test_suspended_rows_are_exempt_from_ohlc_cross_check() -> None:
    # 复刻 SH600472 2007-12-26：停牌日源端 O=H=L 与 close 不一致
    df = _df(
        open=[51.82, 10.1],
        high=[51.82, 10.6],
        low=[51.82, 9.9],
        close=[49.05, 10.3],
        tradestatus=[0, 1],
    )
    result = _by_name(df)["ohlc_consistency"]

    assert result["passed"] is True
    assert result["count"] == 0
    assert result["skipped_suspended"] == 1


def test_null_tradestatus_is_treated_as_trading() -> None:
    df = _df(high=[9.0, 10.6], tradestatus=[None, None])
    result = _by_name(df)["ohlc_consistency"]

    assert result["passed"] is False
    assert result["count"] == 1
    assert result["skipped_suspended"] == 0


def test_volume_negative_counts_rows() -> None:
    result = _by_name(_df(volume=[1000, -1]))["volume_non_negative"]

    assert result["passed"] is False
    assert result["count"] == 1


def test_volume_missing_is_critical() -> None:
    result = _by_name(_df().drop("volume"))["volume_non_negative"]

    assert result["passed"] is False
    assert result["severity"] == "critical"


def test_nonpositive_price_counts_rows() -> None:
    result = _by_name(_df(close=[10.2, 0.0]))["price_positive"]

    assert result["passed"] is False
    assert result["count"] == 1


def test_missing_rate_over_threshold_fails() -> None:
    df = _df(close=[None, None])  # 2/14 单元格为空，超过 10%
    result = _by_name(df)["missing_rate"]

    assert result["passed"] is False
    assert result["severity"] == "warning"


def test_empty_frame_is_not_a_missing_rate_failure() -> None:
    result = _by_name(_df().clear())["missing_rate"]

    assert result["passed"] is True
    assert result["message"] == "空数据"
