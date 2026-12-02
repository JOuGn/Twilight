"""会话失效自愈的验收测试：瞬时错误重登重试，持续错误有限次后抛，未登录不重连。"""

from __future__ import annotations

import sys
from datetime import date

import pytest

from twilight.data.sources.baostock import (
    READ_TIMEOUT_SECONDS,
    BaostockSource,
    SessionNotOpenError,
)

from .test_sources_baostock import FakeBaostock, FakeResult, _bars_result

NETWORK_ERROR = "baostock 调用失败: error_code=10002007 msg=网络接收错误。"


class FlakyBaostock(FakeBaostock):
    """前 failures 次日线调用抛网络错误，之后恢复正常。"""

    def __init__(self, *, failures: int, bars: FakeResult) -> None:
        super().__init__(bars=bars)
        self.failures = failures

    def query_history_k_data_plus(self, code: str, fields: str, **kwargs: str) -> FakeResult:
        self.bar_calls.append((code, {"fields": fields, **kwargs}))
        if len(self.bar_calls) <= self.failures:
            raise RuntimeError(NETWORK_ERROR)
        return self.bars


@pytest.fixture
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("twilight.data.sources.baostock.time.sleep", lambda seconds: None)


def _source_with_reconnect_counter(
    monkeypatch: pytest.MonkeyPatch, fake: FakeBaostock
) -> tuple[BaostockSource, list[int]]:
    src = BaostockSource()
    reconnects: list[int] = []
    monkeypatch.setattr(src, "_session", lambda: fake)
    monkeypatch.setattr(src, "_reconnect", lambda: reconnects.append(1))
    return src, reconnects


def test_transient_network_error_relogs_and_retries(
    monkeypatch: pytest.MonkeyPatch, no_wait
) -> None:
    fake = FlakyBaostock(failures=1, bars=_bars_result())
    src, reconnects = _source_with_reconnect_counter(monkeypatch, fake)

    df = src.fetch_bars("SH600000", date(1999, 11, 1), date(1999, 11, 30))

    assert df.height == 2
    assert len(fake.bar_calls) == 2  # 失败一次后重发同一请求
    assert len(reconnects) == 1


def test_persistent_error_gives_up_after_max_attempts(
    monkeypatch: pytest.MonkeyPatch, no_wait
) -> None:
    fake = FlakyBaostock(failures=99, bars=_bars_result())
    src, reconnects = _source_with_reconnect_counter(monkeypatch, fake)

    with pytest.raises(RuntimeError, match="重试 3 次仍失败"):
        src.fetch_bars("SH600000", date(1999, 11, 1), date(1999, 11, 30))

    assert len(fake.bar_calls) == 3
    assert len(reconnects) == 2  # 最后一次失败直接抛，不再重登


def test_login_sets_socket_timeout_before_connecting(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    """baostock 的 socket 在 login 内部创建，超时必须在它之前设，否则等于没设。"""
    import socket as socket_module
    import sys
    import types

    events: list[str] = []
    monkeypatch.setattr(
        socket_module, "setdefaulttimeout", lambda s: events.append(f"timeout={s}")
    )

    def fake_login() -> types.SimpleNamespace:
        events.append("login")
        return types.SimpleNamespace(error_code="0", error_msg="")

    fake_bs = types.SimpleNamespace(login=fake_login, logout=lambda: None)
    monkeypatch.setitem(sys.modules, "baostock", fake_bs)

    BaostockSource().login()

    assert events == [f"timeout={READ_TIMEOUT_SECONDS}", "login"]


def test_socket_timeout_is_retried_not_blocked_forever(
    monkeypatch: pytest.MonkeyPatch, no_wait
) -> None:
    """2026-10-03 的实测形态：连接半死时 recv 不报错也不返回，设了超时才会变成可重试异常。"""

    class TimeoutBaostock(FakeBaostock):
        def query_history_k_data_plus(self, code: str, fields: str, **kwargs: str) -> FakeResult:
            self.bar_calls.append((code, {}))
            if len(self.bar_calls) == 1:
                raise TimeoutError("timed out")  # socket.timeout 自 3.10 起就是它的别名
            return self.bars

    fake = TimeoutBaostock(bars=_bars_result())
    src, reconnects = _source_with_reconnect_counter(monkeypatch, fake)

    df = src.fetch_bars("SH600000", date(1999, 11, 1), date(1999, 11, 30))

    assert df.height == 2
    assert len(reconnects) == 1


class FlakyLoginBaostock:
    """可控的假 baostock 模块：按次序让 login / 日线调用失败。

    日线结果每次新建，因为游标是一次性消费的。
    """

    def __init__(
        self,
        *,
        fail_login_on: set[int],
        fail_bars_on: set[int],
        bars_factory,
    ) -> None:
        self.fail_login_on = fail_login_on
        self.fail_bars_on = fail_bars_on
        self.bars_factory = bars_factory
        self.login_count = 0
        self.logout_count = 0
        self.bar_count = 0

    def login(self):
        from types import SimpleNamespace

        self.login_count += 1
        if self.login_count in self.fail_login_on:
            return SimpleNamespace(error_code="10002007", error_msg="网络接收错误")
        return SimpleNamespace(error_code="0", error_msg="")

    def logout(self) -> None:
        self.logout_count += 1

    def query_history_k_data_plus(self, code: str, fields: str, **kwargs: str) -> FakeResult:
        self.bar_count += 1
        if self.bar_count in self.fail_bars_on:
            raise RuntimeError(NETWORK_ERROR)
        return self.bars_factory()


def test_failed_reconnect_recovers_on_the_next_symbol(
    monkeypatch: pytest.MonkeyPatch, no_wait
) -> None:
    """2026-10-04 的事故形态：断线后 logout 成功、login 也失败，会话停在关闭态。

    下一票必须继续尝试重登，而不是把「曾经建立过会话」当成调用方用法错误永不自愈。
    """
    fake = FlakyLoginBaostock(
        fail_login_on={2}, fail_bars_on={1}, bars_factory=_bars_result
    )
    monkeypatch.setitem(sys.modules, "baostock", fake)
    src = BaostockSource()
    src.login()

    with pytest.raises(RuntimeError, match="登录失败"):
        src.fetch_bars("SZ002012", date(1999, 11, 1), date(1999, 11, 30))
    assert src._open is False

    df = src.fetch_bars("SZ002013", date(1999, 11, 1), date(1999, 11, 30))
    assert df.height == 2
    assert src._open is True
    assert fake.login_count == 3


def test_usage_guard_still_fires_after_context_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FlakyLoginBaostock(
        fail_login_on=set(), fail_bars_on=set(), bars_factory=_bars_result
    )
    monkeypatch.setitem(sys.modules, "baostock", fake)
    src = BaostockSource()

    with src:
        pass

    assert fake.login_count == 1
    with pytest.raises(SessionNotOpenError, match="会话未打开"):
        src.fetch_bars("SH600000", date(1999, 11, 1), date(1999, 11, 30))
    assert fake.login_count == 1  # 不替调用方兜住漏写 with 的用法错误


def test_missing_login_never_triggers_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    """没登录是用法错误，不能顺手发起一次真实 login。"""
    src = BaostockSource()
    reconnects: list[int] = []
    monkeypatch.setattr(src, "_reconnect", lambda: reconnects.append(1))

    with pytest.raises(SessionNotOpenError, match="会话未打开"):
        src.fetch_bars("SH600000", date(2024, 1, 1), date(2024, 1, 5))

    assert reconnects == []
