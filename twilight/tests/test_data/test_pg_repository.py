"""Repository SQL tests using mocked psycopg connections only."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from twilight.data.contracts import (
    DailyBarContract,
    MarketIssue,
    MarketRunSummary,
    NotificationMessage,
)
from twilight.data.contracts_factor import FactorValue
from twilight.data.pg.repository import ConfigurationError, PgRepository

_NOW = datetime(2026, 11, 5, 8, tzinfo=UTC)


def _bar() -> DailyBarContract:
    return DailyBarContract(
        market="cn",
        exchange="SSE",
        symbol="600000.SH",
        asset_type="equity",
        currency="CNY",
        timezone="Asia/Shanghai",
        trade_date=date(2026, 11, 5),
        price_type="raw",
        unit="CNY/share",
        source="test",
        source_time=_NOW,
        available_at=_NOW + timedelta(minutes=1),
        open=10,
        high=11,
        low=9,
        close=10.5,
        volume=1000,
    )


def _summary() -> MarketRunSummary:
    return MarketRunSummary(
        market="cn",
        trade_date=date(2026, 11, 5),
        run_id="run-1",
        expected_count=10,
        succeeded_count=8,
        missing_count=2,
        failed_count=0,
        status="partial",
        source="test",
        source_time=_NOW,
        available_at=_NOW + timedelta(minutes=1),
        issues=[MarketIssue(reason="data_missing", count=2)],
    )


def _message() -> NotificationMessage:
    return NotificationMessage(title="标题", desp="正文", short="短讯", tags=["日报"])


@pytest.fixture
def mocked_repository():
    repository = PgRepository("postgresql://user:pass@localhost/test")
    pool = MagicMock(name="pool")
    connection = MagicMock(name="connection")
    cursor = MagicMock(name="cursor")
    pool.connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor
    connection.transaction.return_value.__enter__.return_value = None
    repository._pool = pool
    return repository, pool, connection, cursor


def test_missing_dsn_raises_clear_configuration_error(monkeypatch):
    monkeypatch.delenv("TWILIGHT_PG_DSN", raising=False)

    with pytest.raises(ConfigurationError, match="TWILIGHT_PG_DSN"):
        PgRepository()


def test_pool_is_opened_lazily_once():
    pool = MagicMock(name="pool")
    connection = MagicMock(name="connection")
    cursor = MagicMock(name="cursor")
    pool.connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchall.return_value = [{"value": 1}]
    factory = MagicMock(return_value=pool)
    repository = PgRepository("postgresql://user:pass@localhost/test", pool_factory=factory)

    assert repository.fetch_all("SELECT %s AS value", (1,)) == [{"value": 1}]
    repository.fetch_one("SELECT %s AS value", (2,))

    factory.assert_called_once()
    assert factory.call_args.kwargs["open"] is False
    pool.open.assert_called_once_with(wait=True, timeout=30.0)
    cursor.execute.assert_any_call("SELECT %s AS value", (1,))


def test_list_equity_symbols_marks_optional_market_as_text(mocked_repository):
    repository, _, _, cursor = mocked_repository
    cursor.fetchall.return_value = [{"symbol": "600000.SH"}]

    assert repository.list_equity_symbols(
        start_date=date(2025, 1, 1),
        end_date=date(2025, 2, 1),
        market=None,
    ) == ["600000.SH"]

    sql, params = cursor.execute.call_args.args
    assert "CAST(%s AS text) IS NULL OR market = CAST(%s AS text)" in sql
    assert params == (date(2025, 1, 1), date(2025, 2, 1), "raw", None, None)


def test_bulk_upsert_is_parameterized_and_idempotent(mocked_repository):
    repository, _, connection, cursor = mocked_repository

    assert repository.bulk_upsert_daily_bars([_bar()]) == 1
    assert repository.bulk_upsert_daily_bars([_bar()]) == 1

    assert connection.transaction.call_count == 2
    assert cursor.executemany.call_count == 2
    sql, params = cursor.executemany.call_args.args
    assert "INSERT INTO md.equity_daily_bars" in sql
    assert "ON CONFLICT (exchange, symbol, trade_date, price_type) DO UPDATE" in sql
    assert sql.count("%s") == 24
    assert params[0][1] == "600000.SH"
    assert params[0][2] == date(2026, 11, 5)
    partition_calls = [
        call
        for call in cursor.execute.call_args_list
        if "ensure_equity_monthly_partition" in call.args[0]
    ]
    assert [(call.args[0], call.args[1]) for call in partition_calls] == [
        ("SELECT md.ensure_equity_monthly_partition(%s)", (date(2026, 11, 1),)),
        ("SELECT md.ensure_equity_monthly_partition(%s)", (date(2026, 11, 1),)),
    ]


def test_bulk_upsert_routes_index_bars(mocked_repository):
    repository, _, _, cursor = mocked_repository
    bar = DailyBarContract(**_bar().model_dump() | {"asset_type": "index"})

    repository.bulk_upsert_daily_bars([bar])

    assert "INSERT INTO md.index_daily_bars" in cursor.executemany.call_args.args[0]


def test_factor_history_reads_are_batched_and_ordered(mocked_repository):
    repository, _, _, cursor = mocked_repository
    cursor.fetchall.return_value = [{"symbol": "600000.SH"}]

    rows = repository.fetch_equity_history(
        ["600000.SH"], start_date=date(2025, 1, 1), end_date=date(2025, 2, 1)
    )

    assert rows == [{"symbol": "600000.SH"}]
    sql, params = cursor.execute.call_args.args
    assert "symbol = ANY(%s)" in sql
    assert "ORDER BY symbol, trade_date" in sql
    assert params == (["600000.SH"], date(2025, 1, 1), date(2025, 2, 1), "raw")


def test_bulk_factor_upsert_creates_partitions_and_is_idempotent(mocked_repository):
    repository, _, connection, cursor = mocked_repository
    value = FactorValue(
        factor_name="VOL_YZ_20",
        factor_version="v1",
        market="cn",
        exchange="SSE",
        symbol="600000.SH",
        trade_date=date(2025, 1, 2),
        value=0.2,
        source="qlib_pg",
        source_time=_NOW,
        available_at=_NOW,
    )

    assert repository.bulk_upsert_factor_values([value]) == 1
    assert repository.bulk_upsert_factor_values([value]) == 1

    partition_calls = [
        call
        for call in cursor.execute.call_args_list
        if "ensure_factor_monthly_partition" in call.args[0]
    ]
    assert len(partition_calls) == 2
    sql, params = cursor.executemany.call_args.args
    assert "INSERT INTO research.factor_values" in sql
    assert "ON CONFLICT (factor_name, factor_version, exchange, symbol, trade_date)" in sql
    assert params[0][0:6] == (
        "VOL_YZ_20", "v1", "cn", "SSE", "600000.SH", date(2025, 1, 2)
    )


def test_record_market_run_summary_upserts(mocked_repository):
    repository, _, _, cursor = mocked_repository

    repository.record_market_run_summary(_summary())

    sql, params = cursor.execute.call_args.args
    assert "INSERT INTO ops.market_run_summary" in sql
    assert "ON CONFLICT (market, trade_date, run_id) DO UPDATE" in sql
    assert params[0] == "run-1"
    assert params[9].obj == [{"reason": "data_missing", "count": 2, "detail": ""}]


def test_enqueue_notification_supersedes_pending_digest(mocked_repository):
    repository, _, _, cursor = mocked_repository
    cursor.fetchone.return_value = {"id": 1}

    assert repository.enqueue_notification(_message(), date(2026, 11, 5), slot="daily")
    refreshed = _message().model_copy(update={"title": "重跑后的标题"})
    assert repository.enqueue_notification(refreshed, date(2026, 11, 5), slot="daily")

    sql, params = cursor.execute.call_args.args
    assert "ON CONFLICT (trade_date, channel, slot) DO UPDATE SET" in sql
    assert "title = EXCLUDED.title" in sql
    assert "ops.notification_outbox.status = 'pending'" in sql
    assert params[:3] == (date(2026, 11, 5), "serverchan", "daily")
    assert params[3] == "重跑后的标题"


def test_enqueue_notification_never_resurrects_a_sent_digest(mocked_repository):
    repository, _, _, cursor = mocked_repository
    # status='sent' rows are filtered out by the WHERE guard, so DO UPDATE returns nothing.
    cursor.fetchone.return_value = None

    assert not repository.enqueue_notification(_message(), date(2026, 11, 5), slot="daily")


def test_claim_due_notifications_uses_skip_locked_and_filters(mocked_repository):
    repository, _, _, cursor = mocked_repository
    cursor.fetchall.return_value = [{"id": 1}]

    rows = repository.claim_due_notifications(
        _NOW,
        trade_date=date(2026, 11, 5),
        channel="serverchan",
        limit=20,
    )

    assert rows == [{"id": 1}]
    sql, params = cursor.execute.call_args.args
    assert "status IN ('pending', 'failed')" in sql
    assert "attempts < %s" in sql
    assert "next_retry_at <= %s" in sql
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert "SET status = 'sending'" in sql
    assert params == [3, _NOW, _NOW, date(2026, 11, 5), "serverchan", 20, _NOW, _NOW]


def test_list_expired_staging_is_read_only_union(mocked_repository):
    repository, _, _, cursor = mocked_repository
    cursor.fetchall.return_value = []

    assert repository.list_expired_staging(_NOW, limit=10) == []

    sql, params = cursor.execute.call_args.args
    assert "FROM raw.stg_import" in sql
    assert "FROM raw.stg_incremental" in sql
    assert "DELETE" not in sql.upper()
    assert params == (_NOW, _NOW, 10)


def test_mark_notification_sent_and_failed(mocked_repository):
    repository, _, _, cursor = mocked_repository
    cursor.rowcount = 1

    assert repository.mark_notification_sent(7, sent_at=_NOW)
    sql, params = cursor.execute.call_args.args
    assert "SET status = 'sent'" in sql
    assert "next_retry_at = NULL" not in sql
    assert params == (_NOW, _NOW, 7)

    retry_at = _NOW + timedelta(seconds=2)
    assert repository.mark_notification_failed(7, "safe error", next_retry_at=retry_at)
    sql, params = cursor.execute.call_args.args
    assert "attempts = attempts + 1" in sql
    assert params == ("safe error", retry_at, 7)
