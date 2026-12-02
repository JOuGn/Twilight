"""Read-only PostgreSQL access for the Streamlit quant dashboard."""

from __future__ import annotations

import os
from typing import Any

from psycopg import Connection
from psycopg.rows import dict_row

from twilight.data.pg.repository import ConfigurationError


class DashboardRepository:
    """Small read-only repository; never opens a write transaction."""

    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn if dsn is not None else os.getenv("TWILIGHT_PG_DSN", "").strip()
        if not self._dsn:
            raise ConfigurationError("未配置 TWILIGHT_PG_DSN，无法连接量化看板")

    def _fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with Connection.connect(
            self._dsn,
            autocommit=True,
            row_factory=dict_row,
            options="-c default_transaction_read_only=on",
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                return list(cursor.fetchall())

    def market_status(self) -> list[dict[str, Any]]:
        return self._fetch_all(
            """
            SELECT DISTINCT ON (market)
                market, trade_date, run_id, source, status,
                expected_count, succeeded_count, missing_count, failed_count,
                issues, recorded_at
            FROM ops.market_run_summary
            ORDER BY market, trade_date DESC, recorded_at DESC
            """
        )

    def equity_coverage(self) -> list[dict[str, Any]]:
        return self._fetch_all(
            """
            SELECT trade_date, count(DISTINCT symbol) AS symbols, count(*) AS rows
            FROM md.equity_daily_bars
            GROUP BY trade_date
            ORDER BY trade_date DESC
            LIMIT 10
            """
        )

    def security_bars(self, symbol: str, limit: int = 120) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit 必须为正数")
        return self._fetch_all(
            """
            SELECT trade_date, open, high, low, close, volume, amount, source
            FROM md.equity_daily_bars
            WHERE symbol = %s
            ORDER BY trade_date DESC
            LIMIT %s
            """,
            (symbol, limit),
        )

    def pool_counts(self) -> list[dict[str, Any]]:
        return self._fetch_all(
            """
            SELECT pool_name, tier, state, count(*) AS members
            FROM research.pool_membership
            WHERE effective_to IS NULL
            GROUP BY pool_name, tier, state
            ORDER BY pool_name, tier, state
            """
        )

    def latest_factors(
        self,
        factor_name: str,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit 必须为正数")
        return self._fetch_all(
            """
            SELECT DISTINCT ON (symbol)
                symbol, trade_date, value, factor_version, source
            FROM research.factor_values
            WHERE factor_name = %s
            ORDER BY symbol, trade_date DESC
            LIMIT %s
            """,
            (factor_name, limit),
        )


__all__ = ["DashboardRepository"]
