"""Data contract validation tests."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from twilight.data.contracts import (
    DailyBarContract,
    MarketIssue,
    MarketRunSummary,
    NotificationMessage,
)

_NOW = datetime(2026, 11, 5, 8, tzinfo=UTC)


def _bar_data(**overrides):
    data = {
        "market": "cn",
        "exchange": "SSE",
        "symbol": "600000.SH",
        "asset_type": "equity",
        "currency": "CNY",
        "timezone": "Asia/Shanghai",
        "trade_date": date(2026, 11, 5),
        "price_type": "raw",
        "unit": "CNY/share",
        "source": "test",
        "source_time": _NOW,
        "available_at": _NOW + timedelta(minutes=1),
        "open": 10.0,
        "high": 11.0,
        "low": 9.0,
        "close": 10.5,
        "volume": 1000,
    }
    data.update(overrides)
    return data


def _summary_data(**overrides):
    data = {
        "market": "cn",
        "trade_date": date(2026, 11, 5),
        "run_id": "run-1",
        "expected_count": 10,
        "succeeded_count": 10,
        "missing_count": 0,
        "failed_count": 0,
        "status": "normal",
        "source": "test",
        "source_time": _NOW,
        "available_at": _NOW + timedelta(minutes=1),
    }
    data.update(overrides)
    return data


def test_daily_bar_accepts_valid_contract():
    bar = DailyBarContract(**_bar_data())

    assert bar.symbol == "600000.SH"
    assert bar.schema_version == 1
    assert bar.currency == "CNY"


@pytest.mark.parametrize(
    "overrides",
    [
        {"open": 0},
        {"high": -1},
        {"low": 0},
        {"close": -1},
        {"volume": -1},
        {"amount": -1},
        {"high": 10.4},
        {"low": 10.6},
        {"open": 12.0},
        {"close": 8.0},
    ],
)
def test_daily_bar_rejects_invalid_price_volume(overrides):
    with pytest.raises(ValidationError):
        DailyBarContract(**_bar_data(**overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        {"currency": "cny1"},
        {"timezone": "Not/A_Zone"},
        {"source_time": datetime(2026, 11, 5, 8)},
        {"available_at": _NOW - timedelta(seconds=1)},
        {"trade_date": "not-a-date"},
        {"market": "mars"},
        {"exchange": "MARS"},
        {"asset_type": "unknown"},
        {"price_type": "unknown"},
        {"symbol": "bad symbol"},
    ],
)
def test_daily_bar_rejects_invalid_metadata(overrides):
    with pytest.raises(ValidationError):
        DailyBarContract(**_bar_data(**overrides))


def test_daily_bar_requires_ohlcv_and_identity_fields():
    data = _bar_data()
    del data["close"]
    del data["exchange"]

    with pytest.raises(ValidationError) as exc_info:
        DailyBarContract(**data)

    assert "close" in str(exc_info.value)
    assert "exchange" in str(exc_info.value)


def test_market_run_summary_validates_count_consistency_and_status():
    summary = MarketRunSummary(
        **_summary_data(
            succeeded_count=8,
            missing_count=2,
            status="partial",
            issues=[MarketIssue(reason="data_missing", count=2)],
        )
    )
    assert summary.missing_count == 2

    with pytest.raises(ValidationError, match="之和"):
        MarketRunSummary(**_summary_data(succeeded_count=9))

    with pytest.raises(ValidationError, match="正常状态"):
        MarketRunSummary(**_summary_data(succeeded_count=9, missing_count=1))

    with pytest.raises(ValidationError, match="失败状态"):
        MarketRunSummary(**_summary_data(status="failed"))


def test_notification_message_rejects_empty_tags():
    with pytest.raises(ValidationError, match="tags"):
        NotificationMessage(title="标题", desp="正文", short="短讯", tags=[""])
