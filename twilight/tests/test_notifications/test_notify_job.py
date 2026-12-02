"""Daily notify job and CLI dry-run tests."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from typer.testing import CliRunner

from twilight.jobs.notify import DailyNotifyJob
from twilight.main import app
from twilight.notifications.serverchan import SendError, SendResult

_NOW = datetime(2026, 11, 5, 12, tzinfo=UTC)
_DAY = date(2026, 11, 5)


def _row(notification_id=1, **overrides):
    row = {
        "id": notification_id,
        "trade_date": _DAY,
        "channel": "serverchan",
        "slot": "daily",
        "title": "日报",
        "desp": "全部正常",
        "short": "异常 0 项",
        "tags": ["日报"],
        "status": "pending",
        "attempts": 0,
    }
    row.update(overrides)
    return row


class FakeRepository:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.listed = []
        self.claimed = []
        self.sent = []
        self.failed = []

    def list_due_notifications(self, now, **kwargs):
        self.listed.append((now, kwargs))
        return list(self.rows)

    def claim_due_notifications(self, now, **kwargs):
        self.claimed.append((now, kwargs))
        return list(self.rows)

    def mark_notification_sent(self, notification_id, *, sent_at):
        self.sent.append((notification_id, sent_at))
        return True

    def mark_notification_failed(self, notification_id, error, *, next_retry_at):
        self.failed.append((notification_id, error, next_retry_at))
        return True

    def close(self):
        pass


class FakeSender:
    def __init__(self, results=None):
        self.results = list(results or [SendResult(True, 0, "ok", 1)])
        self.messages = []

    def send(self, message):
        self.messages.append(message)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_dry_run_renders_without_claim_send_or_status_update():
    repository = FakeRepository([_row()])
    sender = FakeSender()

    result = DailyNotifyJob(repository, sender, now=lambda: _NOW).run(
        trade_date=_DAY,
        dry_run=True,
    )

    assert result.claimed == 0
    assert result.sent == 0
    assert result.rendered[0].title == "日报"
    assert repository.listed == [(_NOW, {"trade_date": _DAY, "channel": "serverchan"})]
    assert repository.claimed == []
    assert sender.messages == []
    assert repository.sent == []
    assert repository.failed == []


def test_send_success_marks_outbox_sent():
    repository = FakeRepository([_row()])
    sender = FakeSender()

    result = DailyNotifyJob(repository, sender, now=lambda: _NOW).run(trade_date=_DAY)

    assert result.claimed == 1
    assert result.sent == 1
    assert result.failed == 0
    assert sender.messages[0].desp == "全部正常"
    assert repository.sent == [(1, _NOW)]


def test_send_failure_schedules_bounded_retry_and_continues():
    repository = FakeRepository([_row(1), _row(2, slot="intraday")])
    sender = FakeSender(
        [
            SendError("safe failure"),
            SendResult(True, 0, "ok", 1),
        ]
    )

    result = DailyNotifyJob(repository, sender, now=lambda: _NOW).run(trade_date=_DAY)

    assert result.sent == 1
    assert result.failed == 1
    assert repository.failed == [(1, "safe failure", _NOW + timedelta(seconds=2))]
    assert repository.sent == [(2, _NOW)]


def test_unexpected_sender_exception_is_sanitized_and_retried():
    repository = FakeRepository([_row()])
    sender = FakeSender([RuntimeError("secret-like detail")])

    result = DailyNotifyJob(repository, sender, now=lambda: _NOW).run(trade_date=_DAY)

    assert result.failed == 1
    assert repository.failed == [
        (1, "发送异常: RuntimeError", _NOW + timedelta(seconds=2))
    ]


def test_duplicate_outbox_key_is_sent_only_once():
    repository = FakeRepository([_row(1), _row(2)])
    sender = FakeSender()

    result = DailyNotifyJob(repository, sender, now=lambda: _NOW).run(trade_date=_DAY)

    assert result.claimed == 2
    assert result.sent == 1
    assert result.skipped == 1
    assert len(sender.messages) == 1
    assert repository.sent == [(1, _NOW)]


def test_cli_daily_dry_run_does_not_require_sendkey(monkeypatch):
    repository = FakeRepository([_row()])
    monkeypatch.setattr("twilight.data.pg.repository.PgRepository", lambda: repository)

    def unexpected_client():
        raise AssertionError("dry-run 不应构造 ServerChanClient")

    monkeypatch.setattr("twilight.notifications.serverchan.ServerChanClient", unexpected_client)

    result = CliRunner().invoke(app, ["notify", "daily", "--date", "2026-11-05", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "通知预演" in result.output
    assert "日报" in result.output
    assert repository.claimed == []


def test_cli_daily_without_date_processes_all_due(monkeypatch):
    repository = FakeRepository([_row()])
    monkeypatch.setattr("twilight.data.pg.repository.PgRepository", lambda: repository)

    result = CliRunner().invoke(app, ["notify", "daily", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert repository.listed[0][1]["trade_date"] is None


def test_cli_daily_rejects_invalid_date():
    result = CliRunner().invoke(app, ["notify", "daily", "--date", "bad", "--dry-run"])

    assert result.exit_code != 0
    assert "YYYY-MM-DD" in result.output
