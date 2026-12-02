"""PostgreSQL equity ingestion pipeline with staging and daily digest output."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import polars as pl

from twilight.core.logger import logger
from twilight.data.contracts import (
    DailyBarContract,
    Exchange,
    Market,
    MarketIssue,
    MarketRunSummary,
    PriceType,
    RunStatus,
)
from twilight.data.pg.repository import PgRepository
from twilight.data.quality import QualityGateError, run_quality_gate
from twilight.data.sources.base import BarsSource
from twilight.data.sources.symbols import normalize
from twilight.notifications.digest import (
    ReasonCode,
    build_daily_digest,
    next_eight,
    should_defer_to_eight,
)

_EXCHANGE_BY_PREFIX = {"SH": Exchange.SSE, "SZ": Exchange.SZSE, "BJ": Exchange.BSE}


@dataclass
class PipelineReport:
    run_id: str
    expected_count: int = 0
    succeeded_count: int = 0
    missing_count: int = 0
    failed_count: int = 0
    written_rows: int = 0
    suspended_rows: int = 0
    issues: list[MarketIssue] = field(default_factory=list)
    failures: dict[str, str] = field(default_factory=dict)

    @property
    def status(self) -> RunStatus:
        if self.failed_count and self.failed_count == self.expected_count:
            return RunStatus.FAILED
        if self.missing_count or self.failed_count:
            return RunStatus.PARTIAL
        return RunStatus.NORMAL

    def summary(self) -> str:
        return (
            f"run={self.run_id} expected={self.expected_count} "
            f"succeeded={self.succeeded_count} missing={self.missing_count} "
            f"failed={self.failed_count} rows={self.written_rows} "
            f"suspended_rows={self.suspended_rows}"
        )


class EquityPgPipeline:
    """Fetch raw bars, stage them, validate, and publish one canonical copy."""

    def __init__(
        self,
        source: BarsSource,
        repository: PgRepository,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._source = source
        self._repository = repository
        self._clock = clock or (lambda: datetime.now(UTC))

    def run(
        self,
        symbols: Sequence[str],
        start: date,
        end: date,
        *,
        run_id: str | None = None,
        staging_days: int = 3,
    ) -> PipelineReport:
        if end < start:
            raise ValueError("结束日期不能早于起始日期")
        if staging_days <= 0:
            raise ValueError("staging_days 必须为正数")
        normalized = sorted({normalize(symbol) for symbol in symbols})
        if not normalized:
            raise ValueError("股票池不能为空")

        run_id = run_id or f"cn-equity-{datetime.now(UTC):%Y%m%d%H%M%S}-{uuid4().hex[:8]}"
        now = self._aware_now()
        expires_at = now + timedelta(days=staging_days)
        report = PipelineReport(run_id=run_id, expected_count=len(normalized))
        self._repository.start_source_run(
            run_id,
            source=self._source.name,
            market=Market.CN.value,
            dataset="equity_daily_bars",
            start_date=start,
            end_date=end,
            expected_count=len(normalized),
        )

        contracts: list[DailyBarContract] = []
        try:
            for symbol in normalized:
                try:
                    frame = self._source.fetch_bars(symbol, start, end)
                    if frame.height == 0:
                        report.missing_count += 1
                        report.issues.append(
                            MarketIssue(
                                reason=ReasonCode.DATA_MISSING.value,
                                count=1,
                                detail=symbol,
                            )
                        )
                        continue
                    trading_mask = pl.col("tradestatus").fill_null(1) != 0
                    trading_frame = frame.filter(trading_mask)
                    suspended_count = frame.height - trading_frame.height
                    if suspended_count:
                        report.suspended_rows += suspended_count
                        report.issues.append(
                            MarketIssue(
                                reason=ReasonCode.SUSPENDED_DAYS.value,
                                count=suspended_count,
                                detail=symbol,
                            )
                        )
                    if trading_frame.height == 0:
                        report.missing_count += 1
                        report.issues.append(
                            MarketIssue(
                                reason=ReasonCode.DATA_MISSING.value,
                                count=1,
                                detail=symbol,
                            )
                        )
                        continue
                    run_quality_gate(trading_frame, strict=True)
                    fetched_at = self._aware_now()
                    symbol_contracts = self._to_contracts(symbol, trading_frame, fetched_at)
                    self._repository.stage_import(
                        run_id,
                        source=self._source.name,
                        payload={
                            "symbol": symbol,
                            "start": start.isoformat(),
                            "end": end.isoformat(),
                            "bars": self._json_rows(frame),
                        },
                        expires_at=expires_at,
                    )
                    contracts.extend(symbol_contracts)
                    report.succeeded_count += 1
                except QualityGateError as exc:
                    report.failed_count += 1
                    report.failures[symbol] = "quality_gate"
                    report.issues.append(
                        MarketIssue(
                            reason=ReasonCode.QUALITY_FAILED.value,
                            count=1,
                            detail=symbol,
                        )
                    )
                    logger.warning(f"{symbol} 质量门禁失败: {exc}")
                except Exception as exc:
                    report.failed_count += 1
                    report.failures[symbol] = type(exc).__name__
                    report.issues.append(
                        MarketIssue(
                            reason=ReasonCode.SOURCE_ERROR.value,
                            count=1,
                            detail=symbol,
                        )
                    )
                    logger.warning(f"{symbol} 采集失败: {type(exc).__name__}: {exc}")

            report.written_rows = self._repository.bulk_upsert_daily_bars(contracts)
        except Exception as exc:
            self._repository.finish_source_run(
                run_id,
                status="failed",
                succeeded_count=report.succeeded_count,
                missing_count=report.missing_count,
                failed_count=report.failed_count or report.expected_count,
                error=f"{type(exc).__name__}: {exc}",
            )
            raise

        summary = MarketRunSummary(
            market=Market.CN,
            trade_date=end,
            run_id=run_id,
            expected_count=report.expected_count,
            succeeded_count=report.succeeded_count,
            missing_count=report.missing_count,
            failed_count=report.failed_count,
            status=report.status,
            source=self._source.name,
            source_time=now,
            available_at=self._aware_now(),
            issues=report.issues,
        )
        self._repository.record_market_run_summary(summary)
        scheduled_at = next_eight(now) if should_defer_to_eight(now) else now
        self._repository.enqueue_notification(
            build_daily_digest([summary], end),
            end,
            slot="daily",
            scheduled_at=scheduled_at,
        )
        self._repository.finish_source_run(
            run_id,
            status="succeeded" if report.status is RunStatus.NORMAL else report.status.value,
            succeeded_count=report.succeeded_count,
            missing_count=report.missing_count,
            failed_count=report.failed_count,
        )
        logger.info(f"PG 采集完成: {report.summary()}")
        return report

    def _aware_now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("clock 必须返回带时区时间")
        return now.astimezone(UTC)

    @staticmethod
    def _json_rows(frame: pl.DataFrame) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for row in frame.to_dicts():
            rows.append(
                {
                    key: value.isoformat() if isinstance(value, date) else value
                    for key, value in row.items()
                }
            )
        return rows

    def _to_contracts(
        self,
        symbol: str,
        frame: pl.DataFrame,
        fetched_at: datetime,
    ) -> list[DailyBarContract]:
        canonical = normalize(symbol)
        exchange = _EXCHANGE_BY_PREFIX[canonical[:2]]
        contracts: list[DailyBarContract] = []
        for row in frame.to_dicts():
            contracts.append(
                DailyBarContract(
                    market=Market.CN,
                    exchange=exchange,
                    symbol=canonical,
                    asset_type="equity",
                    currency="CNY",
                    timezone="Asia/Shanghai",
                    trade_date=row["date"],
                    price_type=PriceType.RAW,
                    unit="CNY/share",
                    source=self._source.name,
                    source_time=fetched_at,
                    available_at=fetched_at,
                    open=row["open"],
                    high=row["high"],
                    low=row["low"],
                    close=row["close"],
                    volume=row["volume"],
                    amount=row.get("amount"),
                    preclose=row.get("preclose"),
                    turn=row.get("turn"),
                    tradestatus=row.get("tradestatus"),
                    is_st=row.get("is_st"),
                    pct_chg=row.get("pct_chg"),
                )
            )
        return contracts


__all__ = ["EquityPgPipeline", "PipelineReport"]
