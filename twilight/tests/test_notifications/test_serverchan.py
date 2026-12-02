"""ServerChan 3 endpoint, retry, and secret-safety tests."""

from __future__ import annotations

import json

import pytest

from twilight.data.contracts import NotificationMessage
from twilight.notifications.serverchan import SendError, ServerChanClient

_KEY = "sctp123tsecret456"


def _message() -> NotificationMessage:
    return NotificationMessage(
        title="2026-11-05 市场数据日报",
        desp="- CN：缺失 2；数据缺失",
        short="异常 2 项",
        tags=["市场数据", "日报"],
    )


def test_send_uses_uid_endpoint_and_expected_json(monkeypatch):
    calls = []

    def transport(url, headers, body, timeout):
        calls.append((url, headers, json.loads(body), timeout))
        return 200, b'{"code": 0}'

    monkeypatch.setenv("SERVERCHAN_SENDKEY", _KEY)
    result = ServerChanClient(transport=transport, timeout=5).send(_message())

    assert result.success is True
    assert result.code == 0
    assert result.attempts == 1
    assert calls == [
        (
            f"https://123.push.ft07.com/send/{_KEY}.send",
            {"Content-Type": "application/json; charset=utf-8"},
            {
                "title": "2026-11-05 市场数据日报",
                "desp": "- CN：缺失 2；数据缺失",
                "short": "异常 2 项",
                "tags": ["市场数据", "日报"],
            },
            5,
        )
    ]


@pytest.mark.parametrize("key", ["", "SCT123", "sctpxtsecret"])
def test_invalid_or_missing_send_key_is_rejected(monkeypatch, key):
    monkeypatch.setenv("SERVERCHAN_SENDKEY", key)

    with pytest.raises(SendError) as exc_info:
        ServerChanClient()

    if key:
        assert key not in str(exc_info.value)


def test_transient_failure_retries_with_exponential_backoff():
    calls = []
    sleeps = []

    def transport(url, headers, body, timeout):
        calls.append(url)
        if len(calls) < 3:
            raise TimeoutError("timeout")
        return 200, b'{"code": 0}'

    result = ServerChanClient(
        _KEY,
        transport=transport,
        sleep=sleeps.append,
    ).send(_message())

    assert result.attempts == 3
    assert len(calls) == 3
    assert sleeps == [1, 2]


def test_persistent_failure_stops_after_three_and_never_leaks_secret():
    calls = []
    sleeps = []

    def transport(url, headers, body, timeout):
        calls.append(url)
        raise TimeoutError(f"failed for {url}")

    with pytest.raises(SendError) as exc_info:
        ServerChanClient(_KEY, transport=transport, sleep=sleeps.append).send(_message())

    assert len(calls) == 3
    assert sleeps == [1, 2]
    assert _KEY not in str(exc_info.value)
    assert "push.ft07.com" not in str(exc_info.value)


@pytest.mark.parametrize(
    "response",
    [
        (200, b'{"code": 40001}'),
        (200, b'{"code": false}'),
        (500, b'{"code": 0}'),
        (200, b'not-json'),
        (200, b'{}'),
    ],
)
def test_nonzero_http_or_invalid_response_is_not_success(response):
    calls = []

    def transport(url, headers, body, timeout):
        calls.append(url)
        return response

    with pytest.raises(SendError):
        ServerChanClient(_KEY, transport=transport, sleep=lambda _: None).send(_message())

    assert len(calls) == 3
