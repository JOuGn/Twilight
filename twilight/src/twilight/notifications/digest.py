"""Compact daily market digest rendering and delivery timing."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from twilight.data.contracts import MarketRunSummary, NotificationMessage


class ReasonCode(StrEnum):
    DATA_MISSING = "data_missing"
    SOURCE_UNAVAILABLE = "source_unavailable"
    RATE_LIMITED = "rate_limited"
    SOURCE_ERROR = "source_error"
    AUTH_FAILED = "auth_failed"
    NOT_CONFIGURED = "not_configured"
    UPSTREAM_DELAY = "upstream_delay"
    QUALITY_FAILED = "quality_failed"
    SCHEMA_DRIFT = "schema_drift"
    SCHEMA_MISMATCH = "schema_mismatch"
    STALE_DATA = "stale_data"
    CALENDAR_MISSING = "calendar_missing"
    VALIDATION_FAILED = "validation_failed"
    SUSPENDED_DAYS = "suspended_days"
    OTHER = "other"

    @property
    def label(self) -> str:
        return {
            ReasonCode.DATA_MISSING: "数据缺失",
            ReasonCode.SOURCE_UNAVAILABLE: "数据源不可用",
            ReasonCode.RATE_LIMITED: "数据源限流",
            ReasonCode.SOURCE_ERROR: "数据源异常",
            ReasonCode.AUTH_FAILED: "数据源鉴权失败",
            ReasonCode.NOT_CONFIGURED: "数据源未配置",
            ReasonCode.UPSTREAM_DELAY: "上游数据延迟",
            ReasonCode.QUALITY_FAILED: "质量校验未通过",
            ReasonCode.SCHEMA_DRIFT: "接口结构变更",
            ReasonCode.SCHEMA_MISMATCH: "字段结构不一致",
            ReasonCode.STALE_DATA: "数据未更新",
            ReasonCode.CALENDAR_MISSING: "交易日历缺失",
            ReasonCode.VALIDATION_FAILED: "数据校验失败",
            ReasonCode.SUSPENDED_DAYS: "停牌",
            ReasonCode.OTHER: "其他异常",
        }[self]


def should_defer_to_eight(run_at: datetime, timezone: str = "Asia/Shanghai") -> bool:
    zone = ZoneInfo(timezone)
    local = run_at.astimezone(zone) if run_at.tzinfo is not None else run_at.replace(tzinfo=zone)
    return local.hour >= 20 or local.hour < 8


def next_eight(run_at: datetime, timezone: str = "Asia/Shanghai") -> datetime:
    zone = ZoneInfo(timezone)
    local = run_at.astimezone(zone) if run_at.tzinfo is not None else run_at.replace(tzinfo=zone)
    candidate = local.replace(hour=8, minute=0, second=0, microsecond=0)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(UTC)


def _reason_labels(summary: MarketRunSummary) -> list[str]:
    labels: list[str] = []
    for issue in summary.issues:
        if issue.count <= 0:
            continue
        try:
            reason = ReasonCode(issue.reason)
        except ValueError:
            reason = ReasonCode.OTHER
        if reason.label not in labels:
            labels.append(reason.label)
    return labels


def build_daily_digest(
    summaries: list[MarketRunSummary],
    trade_date: date,
) -> NotificationMessage:
    if any(summary.trade_date != trade_date for summary in summaries):
        raise ValueError("摘要交易日与日报日期不一致")

    anomaly_count = sum(summary.missing_count + summary.failed_count for summary in summaries)
    title = f"Twilight {trade_date.isoformat()} 市场数据日报：异常 {anomaly_count} 项"
    abnormal = [
        summary for summary in summaries if summary.missing_count or summary.failed_count
    ]
    if not abnormal:
        body = f"全部正常（{len(summaries)} 个市场）" if summaries else "暂无市场摘要"
    else:
        lines: list[str] = []
        for summary in sorted(abnormal, key=lambda item: item.market.value):
            parts: list[str] = []
            if summary.missing_count:
                parts.append(f"缺失 {summary.missing_count}")
            if summary.failed_count:
                parts.append(f"失败 {summary.failed_count}")
            line = f"- {summary.market.value.upper()}：" + "，".join(parts)
            labels = _reason_labels(summary)
            if labels:
                line += "；" + "；".join(labels)
            elif summary.missing_count or summary.failed_count:
                line += "；原因未标注"
            lines.append(line)
        body = "\n".join(lines)

    return NotificationMessage(
        title=title,
        desp=body,
        short=f"异常 {anomaly_count} 项",
        tags=["市场数据", "日报"],
    )


__all__ = [
    "ReasonCode",
    "build_daily_digest",
    "next_eight",
    "should_defer_to_eight",
]
