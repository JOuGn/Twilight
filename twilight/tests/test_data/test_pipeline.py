"""PG equity pipeline tests with fake source and repository."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from twilight.data.pipeline import EquityPgPipeline
from twilight.data.sources.base import BARS_COLUMNS
from twilight.main import app

_START = date(2026, 11, 2)
_END = date(2026, 11, 5)
_NIGHT = datetime(2026, 11, 5, 15, 0, tzinfo=UTC)


class FakeSource:
    name = "baostock"

    def __init__(self, frames: dict[str, pl.DataFrame | Exception]) -> None:
        self.frames = frames

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        value = self.frames[symbol]
        if isinstance(value, Exception):
            raise value
        return value


class FakeRepository:
    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []
        self.staged: list[dict[str, Any]] = []
        self.upserted: list[list[Any]] = []
        self.summaries: list[Any] = []
        self.notifications: list[dict[str, Any]] = []
        self.finished: list[dict[str, Any]] = []

    def start_source_run(self, run_id: str, **kwargs: Any) -> None:
        self.started.append({"run_id": run_id, **kwargs})

    def stage_import(self, run_id: str, **kwargs: Any) -> bool:
        self.staged.append({"run_id": run_id, **kwargs})
        return True

    def bulk_upsert_daily_bars(self, bars: list[Any]) -> int:
        self.upserted.append(bars)
        return len(bars)

    def record_market_run_summary(self, summary: Any) -> None:
        self.summaries.append(summary)

    def enqueue_notification(self, message: Any, trade_date: date, **kwargs: Any) -> bool:
        self.notifications.append(
            {"message": message, "trade_date": trade_date, **kwargs}
        )
        return True

    def finish_source_run(self, run_id: str, **kwargs: Any) -> None:
        self.finished.append({"run_id": run_id, **kwargs})


def _bars() -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "symbol": "SH600000",
                "date": _END,
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.5,
                "preclose": 10.0,
                "volume": 1000.0,
                "amount": 10500.0,
                "turn": 0.1,
                "tradestatus": 1,
                "pct_chg": 5.0,
                "is_st": 0,
            }
        ],
        schema=BARS_COLUMNS,
    )


def _bars_with_suspended() -> pl.DataFrame:
    return pl.concat(
        [
            _bars(),
            pl.DataFrame(
                [
                    {
                        "symbol": "SH600000",
                        "date": date(2026, 11, 4),
                        "open": 10.0,
                        "high": 10.0,
                        "low": 10.0,
                        "close": 10.0,
                        "preclose": 10.0,
                        "volume": None,
                        "amount": None,
                        "turn": 0.0,
                        "tradestatus": 0,
                        "pct_chg": None,
                        "is_st": 0,
                    }
                ],
                schema=BARS_COLUMNS,
            ),
        ]
    )


def test_pipeline_stages_validates_upserts_and_defers_night_notification():
    repository = FakeRepository()
    source = FakeSource({"SH600000": _bars(), "SZ000001": pl.DataFrame(schema=BARS_COLUMNS)})

    report = EquityPgPipeline(source, repository, clock=lambda: _NIGHT).run(
        ["SH600000", "SZ000001"],
        _START,
        _END,
        run_id="run-1",
    )

    assert report.expected_count == 2
    assert report.succeeded_count == 1
    assert report.missing_count == 1
    assert report.failed_count == 0
    assert report.written_rows == 1
    assert len(repository.staged) == 1
    assert repository.staged[0]["payload"]["bars"][0]["date"] == "2026-11-05"
    assert repository.upserted[0][0].symbol == "SH600000"
    assert repository.summaries[0].status.value == "partial"
    assert repository.finished[0]["status"] == "partial"
    assert repository.notifications[0]["scheduled_at"] == datetime(
        2026, 11, 6, 0, 0, tzinfo=UTC
    )
    assert "缺失 1" in repository.notifications[0]["message"].desp


def test_pipeline_quality_failure_is_counted_and_not_upserted():
    repository = FakeRepository()
    bad = _bars().with_columns(pl.lit(12.0).alias("low"))
    source = FakeSource({"SH600000": bad})

    report = EquityPgPipeline(source, repository, clock=lambda: _NIGHT).run(
        ["SH600000"],
        _START,
        _END,
        run_id="run-bad",
    )

    assert report.failed_count == 1
    assert report.succeeded_count == 0
    assert repository.upserted == [[]]
    assert repository.summaries[0].issues[0].reason == "quality_failed"


def test_pipeline_all_success_finishes_source_run_as_succeeded():
    repository = FakeRepository()
    source = FakeSource({"SH600000": _bars()})

    report = EquityPgPipeline(source, repository, clock=lambda: _NIGHT).run(
        ["SH600000"],
        _START,
        _END,
        run_id="run-ok",
    )

    assert report.status.value == "normal"
    assert repository.finished[0]["status"] == "succeeded"


def test_pipeline_keeps_suspended_rows_in_staging_but_only_publishes_trading_rows():
    repository = FakeRepository()
    source = FakeSource({"SH600000": _bars_with_suspended()})

    report = EquityPgPipeline(source, repository, clock=lambda: _NIGHT).run(
        ["SH600000"],
        _START,
        _END,
        run_id="run-suspended",
    )

    assert report.succeeded_count == 1
    assert report.failed_count == 0
    assert report.missing_count == 0
    assert report.written_rows == 1
    assert report.suspended_rows == 1
    assert len(repository.staged[0]["payload"]["bars"]) == 2
    assert len(repository.upserted[0]) == 1
    assert repository.upserted[0][0].tradestatus == 1
    assert repository.summaries[0].issues[0].reason == "suspended_days"


def test_pipeline_counts_symbol_with_only_suspended_rows_as_missing():
    repository = FakeRepository()
    suspended = _bars_with_suspended().filter(pl.col("tradestatus") == 0)
    source = FakeSource({"SH600000": suspended})

    report = EquityPgPipeline(source, repository, clock=lambda: _NIGHT).run(
        ["SH600000"],
        _START,
        _END,
        run_id="run-all-suspended",
    )

    assert report.succeeded_count == 0
    assert report.missing_count == 1
    assert report.failed_count == 0
    assert repository.upserted == [[]]
    assert repository.summaries[0].issues[-1].reason == "data_missing"


def test_pipeline_rejects_trading_row_with_null_volume():
    repository = FakeRepository()
    bad = _bars().with_columns(pl.lit(None, dtype=pl.Float64).alias("volume"))
    source = FakeSource({"SH600000": bad})

    report = EquityPgPipeline(source, repository, clock=lambda: _NIGHT).run(
        ["SH600000"],
        _START,
        _END,
        run_id="run-null-trading-volume",
    )

    assert report.failed_count == 1
    assert repository.upserted == [[]]


def test_pipeline_rejects_empty_universe():
    with pytest.raises(ValueError, match="股票池"):
        EquityPgPipeline(FakeSource({}), FakeRepository()).run([], _START, _END)


def test_data_pipeline_command_is_registered():
    result = CliRunner().invoke(app, ["data", "pipeline", "run", "--help"])

    assert result.exit_code == 0, result.output
    assert "--staging-days" in result.output
