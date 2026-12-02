"""Claim, send, and settle due outbox notifications."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from twilight.data.contracts import NotificationMessage
from twilight.data.pg.repository import PgRepository
from twilight.notifications.serverchan import Sender, SendError


@dataclass
class NotifyRunResult:
    claimed: int = 0
    sent: int = 0
    failed: int = 0
    skipped: int = 0
    rendered: list[NotificationMessage] = field(default_factory=list)


class DailyNotifyJob:
    def __init__(
        self,
        repository: PgRepository,
        sender: Sender | None,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._sender = sender
        self._now = now or (lambda: datetime.now(UTC))

    @staticmethod
    def _message_from_row(row: dict[str, Any]) -> NotificationMessage:
        return NotificationMessage(
            channel=row["channel"],
            title=row["title"],
            desp=row["desp"],
            short=row["short"],
            tags=row.get("tags") or [],
        )

    def run(self, *, trade_date: date | None = None, dry_run: bool = False) -> NotifyRunResult:
        now = self._now()
        if dry_run:
            rows = self._repository.list_due_notifications(
                now,
                trade_date=trade_date,
                channel="serverchan",
            )
            return NotifyRunResult(
                rendered=[self._message_from_row(row) for row in rows],
            )

        if self._sender is None:
            raise ValueError("非预演模式必须提供 sender")
        rows = self._repository.claim_due_notifications(
            now,
            trade_date=trade_date,
            channel="serverchan",
        )
        result = NotifyRunResult(claimed=len(rows))
        seen: set[tuple[date, str, str]] = set()
        for row in rows:
            key = (row["trade_date"], row["channel"], row["slot"])
            if key in seen:
                result.skipped += 1
                continue
            seen.add(key)

            message = self._message_from_row(row)
            try:
                send_result = self._sender.send(message)
                if not send_result.success:
                    raise SendError(send_result.message or "发送失败")
            except Exception as exc:
                error = (
                    str(exc)
                    if isinstance(exc, SendError)
                    else f"发送异常: {type(exc).__name__}"
                )
                attempts = int(row.get("attempts") or 0)
                delay = min(2 ** (attempts + 1), 3600)
                self._repository.mark_notification_failed(
                    int(row["id"]),
                    error,
                    next_retry_at=now + timedelta(seconds=delay),
                )
                result.failed += 1
            else:
                self._repository.mark_notification_sent(int(row["id"]), sent_at=now)
                result.sent += 1
        return result


__all__ = ["DailyNotifyJob", "NotifyRunResult"]
