"""Versioned factor values written back to PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True, slots=True)
class FactorValue:
    """One long-table factor observation; null means insufficient history."""

    factor_name: str
    factor_version: str
    market: str
    exchange: str
    symbol: str
    trade_date: date
    value: float | None
    source: str
    source_time: datetime
    available_at: datetime
    schema_version: int = 1
