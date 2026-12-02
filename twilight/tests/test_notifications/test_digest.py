"""Digest rendering and nightly defer tests."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from twilight.data.contracts import MarketIssue, MarketRunSummary
from twilight.notifications.digest import (
    ReasonCode,
    build_daily_digest,
    next_eight,
    should_defer_to_eight,
)

_DAY = date(2026, 11, 5)
_NOW = datetime(2026, 11, 5, 8, tzinfo=UTC)


def _summary(market="cn", **overrides):
    data = {
        "market": market,
        "trade_date": _DAY,
        "run_id": f"run-{market}",
        "expected_count": 100,
        "succeeded_count": 100,
        "missing_count": 0,
        "failed_count": 0,
        "status": "normal",
        "source": "test",
        "source_time": _NOW,
        "available_at": _NOW + timedelta(minutes=1),
    }
    data.update(overrides)
    return MarketRunSummary(**data)


def test_all_normal_markets_are_merged_into_one_line():
    message = build_daily_digest([_summary("cn"), _summary("hk")], _DAY)

    assert message.title == "Twilight 2026-11-05 市场数据日报：异常 0 项"
    assert message.desp == "全部正常（2 个市场）"
    assert message.short == "异常 0 项"


def test_abnormal_market_line_only_shows_missing_failed_and_reasons():
    cn = _summary(
        "cn",
        expected_count=100,
        succeeded_count=95,
        missing_count=3,
        failed_count=2,
        status="partial",
        issues=[
            MarketIssue(reason=ReasonCode.DATA_MISSING, count=3),
            MarketIssue(reason=ReasonCode.SOURCE_ERROR, count=2),
        ],
    )
    hk = _summary("hk")

    message = build_daily_digest([hk, cn], _DAY)

    assert "异常 5 项" in message.title
    assert message.desp == "- CN：缺失 3，失败 2；数据缺失；数据源异常"
    assert "HK" not in message.desp
    assert "100" not in message.desp
    assert "95" not in message.desp


def test_unknown_reason_has_safe_fallback():
    summary = _summary(
        "us",
        expected_count=2,
        succeeded_count=1,
        missing_count=1,
        status="partial",
        issues=[MarketIssue(reason="new_reason", count=1)],
    )

    assert "其他异常" in build_daily_digest([summary], _DAY).desp


def test_global_market_and_plan_reason_codes_render_short_labels():
    summary = _summary(
        "global",
        expected_count=2,
        succeeded_count=1,
        missing_count=1,
        status="partial",
        issues=[MarketIssue(reason=ReasonCode.RATE_LIMITED, count=1)],
    )

    message = build_daily_digest([summary], _DAY)

    assert "GLOBAL" in message.desp
    assert "数据源限流" in message.desp


@pytest.mark.parametrize(
    "hour,minute,expected",
    [
        (19, 59, False),
        (20, 0, True),
        (23, 59, True),
        (0, 0, True),
        (7, 59, True),
        (8, 0, False),
        (12, 0, False),
    ],
)
def test_should_defer_to_eight_boundaries(hour, minute, expected):
    run_at = datetime(2026, 11, 5, hour, minute, tzinfo=ZoneInfo("Asia/Shanghai"))

    assert should_defer_to_eight(run_at) is expected


def test_should_defer_converts_timezone_before_checking():
    run_at = datetime(2026, 11, 5, 12, 0, tzinfo=UTC)

    assert should_defer_to_eight(run_at, timezone="Asia/Shanghai") is True


def test_next_eight_uses_next_morning_for_night_runs():
    run_at = datetime(2026, 11, 5, 23, 30, tzinfo=ZoneInfo("Asia/Shanghai"))

    assert next_eight(run_at) == datetime(2026, 11, 6, 0, 0, tzinfo=UTC)


def test_next_eight_keeps_same_morning_before_eight():
    run_at = datetime(2026, 11, 5, 7, 30, tzinfo=ZoneInfo("Asia/Shanghai"))

    assert next_eight(run_at) == datetime(2026, 11, 5, 0, 0, tzinfo=UTC)


def test_digest_rejects_mismatched_trade_date():
    with pytest.raises(ValueError, match="交易日"):
        build_daily_digest([_summary()], date(2026, 11, 6))
