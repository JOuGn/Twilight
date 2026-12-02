"""initial market data and operations schemas

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-05
"""

from __future__ import annotations

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

_SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS md;
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS research;

CREATE TABLE IF NOT EXISTS raw.stg_import (
    run_id text NOT NULL,
    source text NOT NULL,
    payload_hash text NOT NULL,
    payload jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (run_id, payload_hash),
    CONSTRAINT ck_stg_import_expiry CHECK (expires_at > received_at)
);

CREATE TABLE IF NOT EXISTS raw.stg_incremental (
    run_id text NOT NULL,
    source text NOT NULL,
    payload_hash text NOT NULL,
    payload jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (run_id, payload_hash),
    CONSTRAINT ck_stg_incremental_expiry CHECK (expires_at > received_at)
);

CREATE INDEX IF NOT EXISTS ix_stg_import_expiry ON raw.stg_import (expires_at);
CREATE INDEX IF NOT EXISTS ix_stg_incremental_expiry ON raw.stg_incremental (expires_at);

CREATE TABLE IF NOT EXISTS md.securities (
    security_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market text NOT NULL,
    exchange text NOT NULL,
    symbol text NOT NULL,
    asset_type text NOT NULL,
    currency char(3) NOT NULL,
    timezone text NOT NULL,
    name text,
    status text NOT NULL DEFAULT 'active',
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_securities_natural_key UNIQUE (exchange, symbol, asset_type),
    CONSTRAINT ck_securities_currency CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_securities_schema_version CHECK (schema_version >= 1),
    CONSTRAINT ck_securities_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS md.equity_daily_bars (
    exchange text NOT NULL,
    symbol text NOT NULL,
    trade_date date NOT NULL,
    open double precision NOT NULL CHECK (open > 0),
    high double precision NOT NULL CHECK (high > 0),
    low double precision NOT NULL CHECK (low > 0),
    close double precision NOT NULL CHECK (close > 0),
    volume double precision NOT NULL CHECK (volume >= 0),
    amount double precision CHECK (amount >= 0),
    preclose double precision CHECK (preclose > 0),
    turn double precision CHECK (turn >= 0),
    tradestatus integer,
    is_st integer,
    pct_chg double precision,
    market text NOT NULL,
    asset_type text NOT NULL DEFAULT 'equity',
    currency char(3) NOT NULL,
    timezone text NOT NULL,
    price_type text NOT NULL,
    unit text NOT NULL,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exchange, symbol, trade_date, price_type),
    CONSTRAINT ck_equity_ohlc CHECK (low <= open AND low <= close AND high >= open AND high >= close),
    CONSTRAINT ck_equity_currency CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_equity_available_at CHECK (available_at >= source_time),
    CONSTRAINT ck_equity_schema_version CHECK (schema_version >= 1)
) PARTITION BY RANGE (trade_date);

CREATE TABLE IF NOT EXISTS md.equity_daily_bars_default
    PARTITION OF md.equity_daily_bars DEFAULT;

CREATE INDEX IF NOT EXISTS ix_equity_daily_date_symbol
    ON md.equity_daily_bars (trade_date, exchange, symbol);

CREATE OR REPLACE FUNCTION md.ensure_equity_monthly_partition(month_start date)
RETURNS void
LANGUAGE plpgsql
AS $function$
DECLARE
    partition_name text;
    next_month date;
BEGIN
    IF month_start IS NULL OR date_trunc('month', month_start)::date <> month_start THEN
        RAISE EXCEPTION 'month_start must be the first day of a month';
    END IF;
    partition_name := 'md.equity_daily_bars_' || to_char(month_start, 'YYYYMM');
    next_month := (month_start + interval '1 month')::date;
    EXECUTE 'CREATE TABLE IF NOT EXISTS ' || partition_name ||
        ' PARTITION OF md.equity_daily_bars FOR VALUES FROM (' ||
        quote_literal(month_start) || ') TO (' || quote_literal(next_month) || ')';
END;
$function$;

CREATE TABLE IF NOT EXISTS md.index_daily_bars (
    exchange text NOT NULL,
    symbol text NOT NULL,
    trade_date date NOT NULL,
    open double precision NOT NULL CHECK (open > 0),
    high double precision NOT NULL CHECK (high > 0),
    low double precision NOT NULL CHECK (low > 0),
    close double precision NOT NULL CHECK (close > 0),
    volume double precision NOT NULL CHECK (volume >= 0),
    amount double precision CHECK (amount >= 0),
    preclose double precision CHECK (preclose > 0),
    turn double precision CHECK (turn >= 0),
    tradestatus integer,
    is_st integer,
    pct_chg double precision,
    market text NOT NULL,
    asset_type text NOT NULL DEFAULT 'index',
    currency char(3) NOT NULL,
    timezone text NOT NULL,
    price_type text NOT NULL,
    unit text NOT NULL,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exchange, symbol, trade_date, price_type),
    CONSTRAINT ck_index_ohlc CHECK (low <= open AND low <= close AND high >= open AND high >= close),
    CONSTRAINT ck_index_currency CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_index_available_at CHECK (available_at >= source_time),
    CONSTRAINT ck_index_schema_version CHECK (schema_version >= 1)
);

CREATE INDEX IF NOT EXISTS ix_index_daily_date_symbol
    ON md.index_daily_bars (trade_date, exchange, symbol);

CREATE TABLE IF NOT EXISTS md.corporate_actions (
    exchange text NOT NULL,
    symbol text NOT NULL,
    ex_date date NOT NULL,
    action_type text NOT NULL,
    record_date date,
    pay_date date,
    ratio numeric,
    cash_amount numeric CHECK (cash_amount >= 0),
    currency char(3),
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (exchange, symbol, ex_date, action_type),
    CONSTRAINT ck_corporate_actions_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS md.bond_yields (
    exchange text NOT NULL,
    symbol text NOT NULL,
    trade_date date NOT NULL,
    yield_type text NOT NULL,
    tenor text NOT NULL,
    yield double precision NOT NULL,
    market text NOT NULL,
    currency char(3) NOT NULL,
    timezone text NOT NULL,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (exchange, symbol, trade_date, yield_type, tenor),
    CONSTRAINT ck_bond_yields_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS md.fx_daily_bars (
    base_currency char(3) NOT NULL,
    quote_currency char(3) NOT NULL,
    trade_date date NOT NULL,
    open double precision NOT NULL CHECK (open > 0),
    high double precision NOT NULL CHECK (high > 0),
    low double precision NOT NULL CHECK (low > 0),
    close double precision NOT NULL CHECK (close > 0),
    market text NOT NULL,
    timezone text NOT NULL,
    price_type text NOT NULL,
    unit text NOT NULL,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (base_currency, quote_currency, trade_date),
    CONSTRAINT ck_fx_distinct_currency CHECK (base_currency <> quote_currency),
    CONSTRAINT ck_fx_ohlc CHECK (low <= open AND low <= close AND high >= open AND high >= close),
    CONSTRAINT ck_fx_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS md.commodity_daily_bars (
    exchange text NOT NULL,
    symbol text NOT NULL,
    trade_date date NOT NULL,
    open double precision NOT NULL CHECK (open > 0),
    high double precision NOT NULL CHECK (high > 0),
    low double precision NOT NULL CHECK (low > 0),
    close double precision NOT NULL CHECK (close > 0),
    volume double precision NOT NULL CHECK (volume >= 0),
    market text NOT NULL,
    asset_type text NOT NULL DEFAULT 'commodity',
    currency char(3) NOT NULL,
    timezone text NOT NULL,
    price_type text NOT NULL,
    unit text NOT NULL,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (exchange, symbol, trade_date, price_type),
    CONSTRAINT ck_commodity_ohlc CHECK (low <= open AND low <= close AND high >= open AND high >= close),
    CONSTRAINT ck_commodity_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS md.calendar (
    market text NOT NULL,
    exchange text NOT NULL,
    trade_date date NOT NULL,
    is_open boolean NOT NULL,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (market, exchange, trade_date),
    CONSTRAINT ck_calendar_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS ops.source_run (
    run_id text PRIMARY KEY,
    source text NOT NULL,
    market text,
    dataset text NOT NULL,
    start_date date,
    end_date date,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed')),
    expected_count bigint NOT NULL DEFAULT 0 CHECK (expected_count >= 0),
    succeeded_count bigint NOT NULL DEFAULT 0 CHECK (succeeded_count >= 0),
    missing_count bigint NOT NULL DEFAULT 0 CHECK (missing_count >= 0),
    failed_count bigint NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error text
);

CREATE TABLE IF NOT EXISTS ops.quality_issue (
    issue_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id text,
    market text,
    trade_date date,
    exchange text,
    symbol text,
    issue_type text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
    reason text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.audit_sample (
    sample_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id text,
    market text,
    trade_date date,
    exchange text,
    symbol text,
    field_name text NOT NULL,
    raw_value text,
    canonical_value text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.market_run_summary (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id text NOT NULL,
    market text NOT NULL,
    trade_date date NOT NULL,
    source text NOT NULL,
    status text NOT NULL CHECK (status IN ('normal', 'partial', 'failed')),
    expected_count integer NOT NULL CHECK (expected_count >= 0),
    succeeded_count integer NOT NULL CHECK (succeeded_count >= 0),
    missing_count integer NOT NULL CHECK (missing_count >= 0),
    failed_count integer NOT NULL CHECK (failed_count >= 0),
    issues jsonb NOT NULL DEFAULT '[]'::jsonb,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_market_run_summary UNIQUE (market, trade_date, run_id),
    CONSTRAINT ck_market_summary_counts CHECK (
        succeeded_count + missing_count + failed_count = expected_count
    ),
    CONSTRAINT ck_market_summary_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS ops.notification_outbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trade_date date NOT NULL,
    channel text NOT NULL,
    slot text NOT NULL,
    title text NOT NULL,
    desp text NOT NULL,
    short text NOT NULL,
    tags jsonb NOT NULL DEFAULT '[]'::jsonb,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'sending', 'sent', 'failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_retry_at timestamptz NOT NULL DEFAULT now(),
    claimed_at timestamptz,
    sent_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_notification_outbox_key UNIQUE (trade_date, channel, slot)
);

CREATE INDEX IF NOT EXISTS ix_notification_outbox_due
    ON ops.notification_outbox (next_retry_at, id)
    WHERE status IN ('pending', 'failed');

CREATE TABLE IF NOT EXISTS research.universe_membership (
    universe text NOT NULL,
    market text NOT NULL,
    exchange text NOT NULL,
    symbol text NOT NULL,
    status text NOT NULL,
    reason text,
    rule_version text NOT NULL DEFAULT 'v1',
    effective_from date NOT NULL,
    effective_to date,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (universe, exchange, symbol, effective_from),
    CONSTRAINT ck_universe_effective_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CONSTRAINT ck_universe_available_at CHECK (available_at >= source_time)
);

CREATE TABLE IF NOT EXISTS research.pool_membership (
    pool_name text NOT NULL,
    market text NOT NULL,
    exchange text NOT NULL,
    symbol text NOT NULL,
    tier text NOT NULL,
    state text NOT NULL,
    target_weight numeric,
    decision_time timestamptz NOT NULL,
    reason text,
    rule_version text NOT NULL DEFAULT 'v1',
    effective_from date NOT NULL,
    effective_to date,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (pool_name, exchange, symbol, effective_from),
    CONSTRAINT ck_pool_effective_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CONSTRAINT ck_pool_target_weight CHECK (target_weight IS NULL OR target_weight >= 0),
    CONSTRAINT ck_pool_available_at CHECK (available_at >= source_time),
    CONSTRAINT ck_pool_decision_time CHECK (decision_time <= available_at)
);

CREATE TABLE IF NOT EXISTS research.factor_values (
    factor_name text NOT NULL,
    factor_version text NOT NULL DEFAULT 'v1',
    market text NOT NULL,
    exchange text NOT NULL,
    symbol text NOT NULL,
    trade_date date NOT NULL,
    value double precision,
    source text NOT NULL,
    source_time timestamptz NOT NULL,
    available_at timestamptz NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (factor_name, factor_version, exchange, symbol, trade_date),
    CONSTRAINT ck_factor_values_available_at CHECK (available_at >= source_time)
) PARTITION BY RANGE (trade_date);

CREATE TABLE IF NOT EXISTS research.factor_values_default
    PARTITION OF research.factor_values DEFAULT;

CREATE OR REPLACE FUNCTION research.ensure_factor_monthly_partition(month_start date)
RETURNS void
LANGUAGE plpgsql
AS $function$
DECLARE
    partition_name text;
    next_month date;
BEGIN
    IF month_start IS NULL OR date_trunc('month', month_start)::date <> month_start THEN
        RAISE EXCEPTION 'month_start must be the first day of a month';
    END IF;
    partition_name := 'research.factor_values_' || to_char(month_start, 'YYYYMM');
    next_month := (month_start + interval '1 month')::date;
    EXECUTE 'CREATE TABLE IF NOT EXISTS ' || partition_name ||
        ' PARTITION OF research.factor_values FOR VALUES FROM (' ||
        quote_literal(month_start) || ') TO (' || quote_literal(next_month) || ')';
END;
$function$;
"""

_DOWNGRADE_SQL = """
DROP FUNCTION IF EXISTS research.ensure_factor_monthly_partition(date);
DROP TABLE IF EXISTS research.factor_values;
DROP TABLE IF EXISTS research.pool_membership;
DROP TABLE IF EXISTS research.universe_membership;
DROP TABLE IF EXISTS ops.notification_outbox;
DROP TABLE IF EXISTS ops.market_run_summary;
DROP TABLE IF EXISTS ops.audit_sample;
DROP TABLE IF EXISTS ops.quality_issue;
DROP TABLE IF EXISTS ops.source_run;
DROP TABLE IF EXISTS md.calendar;
DROP TABLE IF EXISTS md.commodity_daily_bars;
DROP TABLE IF EXISTS md.fx_daily_bars;
DROP TABLE IF EXISTS md.bond_yields;
DROP TABLE IF EXISTS md.corporate_actions;
DROP TABLE IF EXISTS md.index_daily_bars;
DROP FUNCTION IF EXISTS md.ensure_equity_monthly_partition(date);
DROP TABLE IF EXISTS md.equity_daily_bars;
DROP TABLE IF EXISTS md.securities;
DROP TABLE IF EXISTS raw.stg_incremental;
DROP TABLE IF EXISTS raw.stg_import;
DROP SCHEMA IF EXISTS research;
DROP SCHEMA IF EXISTS ops;
DROP SCHEMA IF EXISTS md;
DROP SCHEMA IF EXISTS raw;
"""


def upgrade() -> None:
    op.execute(_SCHEMA_SQL)


def downgrade() -> None:
    op.execute(_DOWNGRADE_SQL)
