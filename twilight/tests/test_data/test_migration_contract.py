"""Initial schema contract tests for the single-copy canonical model."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "0001_initial.py"
)


@pytest.fixture(scope="module")
def schema_sql() -> str:
    spec = importlib.util.spec_from_file_location("twilight_initial_migration", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module._SCHEMA_SQL)


def test_raw_staging_tables_have_expiry_indexes(schema_sql: str) -> None:
    assert "CREATE TABLE IF NOT EXISTS raw.stg_import" in schema_sql
    assert "CREATE TABLE IF NOT EXISTS raw.stg_incremental" in schema_sql
    assert "ix_stg_import_expiry" in schema_sql
    assert "ix_stg_incremental_expiry" in schema_sql


def test_canonical_daily_primary_keys_exclude_source(schema_sql: str) -> None:
    assert schema_sql.count(
        "PRIMARY KEY (exchange, symbol, trade_date, price_type)"
    ) == 3
    assert "PRIMARY KEY (exchange, symbol, trade_date, price_type, source)" not in schema_sql


def test_factor_values_are_versioned_and_monthly_partitioned(schema_sql: str) -> None:
    assert "factor_version text NOT NULL DEFAULT 'v1'" in schema_sql
    assert "PRIMARY KEY (factor_name, factor_version, exchange, symbol, trade_date)" in schema_sql
    assert "research.factor_values_default" in schema_sql
    assert "research.ensure_factor_monthly_partition" in schema_sql


def test_pool_membership_contains_decision_and_tier_fields(schema_sql: str) -> None:
    assert "tier text NOT NULL" in schema_sql
    assert "state text NOT NULL" in schema_sql
    assert "target_weight numeric" in schema_sql
    assert "decision_time timestamptz NOT NULL" in schema_sql
    assert "rule_version text NOT NULL DEFAULT 'v1'" in schema_sql
