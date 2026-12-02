"""Parameterized PostgreSQL repository built on psycopg 3."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from twilight.data.contracts import (
    AssetType,
    DailyBarContract,
    MarketRunSummary,
    NotificationMessage,
)
from twilight.data.contracts_factor import FactorValue

_DAILY_COLUMNS = (
    "exchange, symbol, trade_date, open, high, low, close, volume, amount, "
    "preclose, turn, tradestatus, is_st, pct_chg, "
    "market, asset_type, currency, timezone, price_type, unit, source, "
    "source_time, available_at, schema_version"
)
_DAILY_CONFLICT = "exchange, symbol, trade_date, price_type"
_DAILY_UPDATE = """
open = EXCLUDED.open,
high = EXCLUDED.high,
low = EXCLUDED.low,
close = EXCLUDED.close,
volume = EXCLUDED.volume,
amount = EXCLUDED.amount,
preclose = EXCLUDED.preclose,
turn = EXCLUDED.turn,
tradestatus = EXCLUDED.tradestatus,
is_st = EXCLUDED.is_st,
pct_chg = EXCLUDED.pct_chg,
market = EXCLUDED.market,
asset_type = EXCLUDED.asset_type,
currency = EXCLUDED.currency,
timezone = EXCLUDED.timezone,
unit = EXCLUDED.unit,
source = EXCLUDED.source,
source_time = EXCLUDED.source_time,
available_at = EXCLUDED.available_at,
schema_version = EXCLUDED.schema_version
"""
_DAILY_TABLES = {
    AssetType.EQUITY: "md.equity_daily_bars",
    AssetType.INDEX: "md.index_daily_bars",
}
_OUTBOX_COLUMNS = """
o.id, o.trade_date, o.channel, o.slot, o.title, o.desp, o.short, o.tags,
o.status, o.attempts, o.next_retry_at, o.claimed_at, o.sent_at, o.last_error,
o.created_at, o.updated_at
"""
MAX_NOTIFICATION_ATTEMPTS = 3


class ConfigurationError(RuntimeError):
    """Raised when required runtime configuration is missing."""


class PgRepository:
    """Small synchronous repository with a lazily opened connection pool."""

    def __init__(
        self,
        dsn: str | None = None,
        *,
        pool_factory: Callable[..., ConnectionPool] = ConnectionPool,
    ) -> None:
        self._dsn = dsn if dsn is not None else os.getenv("TWILIGHT_PG_DSN", "").strip()
        if not self._dsn:
            raise ConfigurationError("未配置 TWILIGHT_PG_DSN，无法连接 PostgreSQL")
        self._pool_factory = pool_factory
        self._pool: ConnectionPool | None = None
        self._pool_lock = threading.Lock()

    def _ensure_pool(self) -> ConnectionPool:
        if self._pool is None:
            with self._pool_lock:
                if self._pool is None:
                    pool = self._pool_factory(
                        conninfo=self._dsn,
                        min_size=1,
                        max_size=10,
                        open=False,
                        timeout=30.0,
                        kwargs={"row_factory": dict_row, "autocommit": True},
                    )
                    try:
                        pool.open(wait=True, timeout=30.0)
                    except Exception:
                        pool.close()
                        raise
                    self._pool = pool
        return self._pool

    @contextmanager
    def connection(self) -> Iterator[Connection[Any]]:
        with self._ensure_pool().connection() as conn:
            yield conn

    @contextmanager
    def transaction(self) -> Iterator[Connection[Any]]:
        with self.connection() as conn:
            with conn.transaction():
                yield conn

    def close(self) -> None:
        with self._pool_lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None

    def fetch_all(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                return list(cursor.fetchall())

    def fetch_one(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchone()

    def list_equity_symbols(
        self,
        *,
        start_date: date,
        end_date: date,
        price_type: str = "raw",
        market: str | None = None,
    ) -> list[str]:
        """List symbols with canonical bars in the requested interval."""
        sql = """
            SELECT DISTINCT symbol
            FROM md.equity_daily_bars
            WHERE trade_date >= %s AND trade_date <= %s AND price_type = %s
              AND (CAST(%s AS text) IS NULL OR market = CAST(%s AS text))
            ORDER BY symbol
        """
        return [
            row["symbol"]
            for row in self.fetch_all(
                sql, (start_date, end_date, price_type, market, market)
            )
        ]

    def fetch_equity_history(
        self,
        symbols: list[str],
        *,
        start_date: date,
        end_date: date,
        price_type: str = "raw",
    ) -> list[dict[str, Any]]:
        """Read ordered canonical OHLCV plus availability metadata for a batch."""
        if not symbols:
            return []
        sql = """
            SELECT symbol, exchange, market, trade_date, open, high, low, close,
                   volume, source_time, available_at
            FROM md.equity_daily_bars
            WHERE symbol = ANY(%s) AND trade_date >= %s AND trade_date <= %s
              AND price_type = %s
            ORDER BY symbol, trade_date
        """
        return self.fetch_all(sql, (symbols, start_date, end_date, price_type))

    def bulk_upsert_factor_values(self, values: Sequence[FactorValue]) -> int:
        """Idempotently write long-table factors, creating monthly partitions."""
        if not values:
            return 0
        sql = """
            INSERT INTO research.factor_values (
                factor_name, factor_version, market, exchange, symbol, trade_date,
                value, source, source_time, available_at, schema_version
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (factor_name, factor_version, exchange, symbol, trade_date)
            DO UPDATE SET
                market = EXCLUDED.market,
                value = EXCLUDED.value,
                source = EXCLUDED.source,
                source_time = EXCLUDED.source_time,
                available_at = EXCLUDED.available_at,
                schema_version = EXCLUDED.schema_version
        """
        with self.transaction() as conn:
            with conn.cursor() as cursor:
                months = sorted({value.trade_date.replace(day=1) for value in values})
                for month in months:
                    cursor.execute(
                        "SELECT research.ensure_factor_monthly_partition(%s)", (month,)
                    )
                cursor.executemany(
                    sql,
                    [
                        (
                            value.factor_name,
                            value.factor_version,
                            value.market,
                            value.exchange,
                            value.symbol,
                            value.trade_date,
                            value.value,
                            value.source,
                            value.source_time,
                            value.available_at,
                            value.schema_version,
                        )
                        for value in values
                    ],
                )
        return len(values)

    def bulk_upsert_daily_bars(self, bars: Sequence[DailyBarContract]) -> int:
        grouped: dict[str, list[tuple[Any, ...]]] = {}
        for bar in bars:
            table = _DAILY_TABLES.get(bar.asset_type)
            if table is None:
                raise ValueError(f"暂不支持日线资产类型: {bar.asset_type.value}")
            grouped.setdefault(table, []).append(self._bar_params(bar))

        written = 0
        if not grouped:
            return 0
        with self.transaction() as conn:
            with conn.cursor() as cursor:
                for table, rows in grouped.items():
                    if table == _DAILY_TABLES[AssetType.EQUITY]:
                        months = sorted({row[2].replace(day=1) for row in rows})
                        for month in months:
                            cursor.execute(
                                "SELECT md.ensure_equity_monthly_partition(%s)",
                                (month,),
                            )
                    placeholders = ", ".join(["%s"] * 24)
                    sql = f"""
                        INSERT INTO {table} ({_DAILY_COLUMNS})
                        VALUES ({placeholders})
                        ON CONFLICT ({_DAILY_CONFLICT}) DO UPDATE SET
                        {_DAILY_UPDATE}
                    """
                    cursor.executemany(sql, rows)
                    written += len(rows)
        return written

    @staticmethod
    def _bar_params(bar: DailyBarContract) -> tuple[Any, ...]:
        return (
            bar.exchange.value,
            bar.symbol,
            bar.trade_date,
            bar.open,
            bar.high,
            bar.low,
            bar.close,
            bar.volume,
            bar.amount,
            bar.preclose,
            bar.turn,
            bar.tradestatus,
            bar.is_st,
            bar.pct_chg,
            bar.market.value,
            bar.asset_type.value,
            bar.currency,
            bar.timezone,
            bar.price_type.value,
            bar.unit,
            bar.source,
            bar.source_time,
            bar.available_at,
            bar.schema_version,
        )

    def start_source_run(
        self,
        run_id: str,
        *,
        source: str,
        market: str,
        dataset: str,
        start_date: date,
        end_date: date,
        expected_count: int,
    ) -> None:
        sql = """
            INSERT INTO ops.source_run (
                run_id, source, market, dataset, start_date, end_date,
                status, expected_count
            ) VALUES (%s, %s, %s, %s, %s, %s, 'running', %s)
            ON CONFLICT (run_id) DO UPDATE SET
                status = 'running',
                started_at = now(),
                finished_at = NULL,
                error = NULL
        """
        params = (run_id, source, market, dataset, start_date, end_date, expected_count)
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)

    def finish_source_run(
        self,
        run_id: str,
        *,
        status: str,
        succeeded_count: int,
        missing_count: int,
        failed_count: int,
        error: str | None = None,
    ) -> None:
        if status not in {"succeeded", "partial", "failed"}:
            raise ValueError("source run 结束状态无效")
        sql = """
            UPDATE ops.source_run
            SET status = %s, succeeded_count = %s, missing_count = %s,
                failed_count = %s, finished_at = now(), error = %s
            WHERE run_id = %s
        """
        params = (status, succeeded_count, missing_count, failed_count, error, run_id)
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)

    def stage_import(
        self,
        run_id: str,
        *,
        source: str,
        payload: dict[str, Any],
        expires_at: datetime,
    ) -> bool:
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("expires_at 必须带时区")
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        payload_hash = hashlib.blake2b(encoded, digest_size=16).hexdigest()
        sql = """
            INSERT INTO raw.stg_import (
                run_id, source, payload_hash, payload, expires_at
            ) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (run_id, payload_hash) DO NOTHING
            RETURNING payload_hash
        """
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (run_id, source, payload_hash, Jsonb(payload), expires_at))
                return cursor.fetchone() is not None

    def list_expired_staging(
        self,
        now: datetime,
        *,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit 必须为正数")
        sql = """
            SELECT 'import' AS dataset, run_id, source, payload_hash, expires_at
            FROM raw.stg_import
            WHERE expires_at <= %s
            UNION ALL
            SELECT 'incremental' AS dataset, run_id, source, payload_hash, expires_at
            FROM raw.stg_incremental
            WHERE expires_at <= %s
            ORDER BY expires_at
            LIMIT %s
        """
        return self.fetch_all(sql, (now, now, limit))

    def record_market_run_summary(self, summary: MarketRunSummary) -> None:
        sql = """
            INSERT INTO ops.market_run_summary (
                run_id, market, trade_date, source, status, expected_count,
                succeeded_count, missing_count, failed_count, issues,
                source_time, available_at, schema_version
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (market, trade_date, run_id) DO UPDATE SET
                source = EXCLUDED.source,
                status = EXCLUDED.status,
                expected_count = EXCLUDED.expected_count,
                succeeded_count = EXCLUDED.succeeded_count,
                missing_count = EXCLUDED.missing_count,
                failed_count = EXCLUDED.failed_count,
                issues = EXCLUDED.issues,
                source_time = EXCLUDED.source_time,
                available_at = EXCLUDED.available_at,
                schema_version = EXCLUDED.schema_version,
                recorded_at = now()
        """
        params = (
            summary.run_id,
            summary.market.value,
            summary.trade_date,
            summary.source,
            summary.status.value,
            summary.expected_count,
            summary.succeeded_count,
            summary.missing_count,
            summary.failed_count,
            Jsonb([issue.model_dump(mode="json") for issue in summary.issues]),
            summary.source_time,
            summary.available_at,
            summary.schema_version,
        )
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)

    def enqueue_notification(
        self,
        message: NotificationMessage,
        trade_date: date,
        *,
        slot: str = "daily",
        scheduled_at: datetime | None = None,
    ) -> bool:
        if not slot:
            raise ValueError("slot 不能为空")
        scheduled = scheduled_at or datetime.now(UTC)
        if scheduled.tzinfo is None or scheduled.utcoffset() is None:
            raise ValueError("scheduled_at 必须带时区")
        sql = """
            INSERT INTO ops.notification_outbox (
                trade_date, channel, slot, title, desp, short, tags,
                status, next_retry_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending', %s)
            ON CONFLICT (trade_date, channel, slot) DO UPDATE SET
                title = EXCLUDED.title,
                desp = EXCLUDED.desp,
                short = EXCLUDED.short,
                tags = EXCLUDED.tags,
                next_retry_at = EXCLUDED.next_retry_at
            WHERE ops.notification_outbox.status = 'pending'
            RETURNING id
        """
        params = (
            trade_date,
            message.channel.value,
            slot,
            message.title,
            message.desp,
            message.short,
            Jsonb(message.tags),
            scheduled,
        )
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchone() is not None

    @staticmethod
    def _due_filters(
        now: datetime,
        trade_date: date | None,
        channel: str | None,
    ) -> tuple[str, list[Any]]:
        clauses = [
            "attempts < %s",
            "("
            "(status IN ('pending', 'failed') AND next_retry_at <= %s)"
            " OR (status = 'sending' AND claimed_at < %s - interval '15 minutes')"
            ")",
        ]
        params: list[Any] = [MAX_NOTIFICATION_ATTEMPTS, now, now]
        if trade_date is not None:
            clauses.append("trade_date = %s")
            params.append(trade_date)
        if channel is not None:
            clauses.append("channel = %s")
            params.append(channel)
        return " AND ".join(clauses), params

    def list_due_notifications(
        self,
        now: datetime,
        *,
        trade_date: date | None = None,
        channel: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit 必须为正数")
        where, params = self._due_filters(now, trade_date, channel)
        params.append(limit)
        sql = f"""
            SELECT {_OUTBOX_COLUMNS}
            FROM ops.notification_outbox AS o
            WHERE {where}
            ORDER BY o.next_retry_at, o.id
            LIMIT %s
        """
        return self.fetch_all(sql, params)

    def claim_due_notifications(
        self,
        now: datetime,
        *,
        trade_date: date | None = None,
        channel: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit 必须为正数")
        where, params = self._due_filters(now, trade_date, channel)
        params.extend([limit, now, now])
        sql = f"""
            WITH due AS (
                SELECT o.id
                FROM ops.notification_outbox AS o
                WHERE {where}
                ORDER BY o.next_retry_at, o.id
                FOR UPDATE SKIP LOCKED
                LIMIT %s
            )
            UPDATE ops.notification_outbox AS o
            SET status = 'sending', claimed_at = %s, updated_at = %s
            FROM due
            WHERE o.id = due.id
            RETURNING {_OUTBOX_COLUMNS}
        """
        return self.fetch_all(sql, params)

    def mark_notification_sent(
        self,
        notification_id: int,
        *,
        sent_at: datetime | None = None,
    ) -> bool:
        sent = sent_at or datetime.now(UTC)
        sql = """
            UPDATE ops.notification_outbox
            SET status = 'sent', sent_at = %s, last_error = NULL,
                claimed_at = NULL, updated_at = %s
            WHERE id = %s AND status = 'sending'
        """
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (sent, sent, notification_id))
                return cursor.rowcount > 0

    def mark_notification_failed(
        self,
        notification_id: int,
        error: str,
        *,
        next_retry_at: datetime,
    ) -> bool:
        if next_retry_at.tzinfo is None or next_retry_at.utcoffset() is None:
            raise ValueError("next_retry_at 必须带时区")
        sql = """
            UPDATE ops.notification_outbox
            SET status = 'failed', attempts = attempts + 1, last_error = %s,
                next_retry_at = %s, claimed_at = NULL, updated_at = now()
            WHERE id = %s AND status = 'sending'
        """
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (error[:1000], next_retry_at, notification_id))
                return cursor.rowcount > 0
