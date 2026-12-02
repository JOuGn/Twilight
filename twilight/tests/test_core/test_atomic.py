"""原子写原语的重试契约。

Windows 上 os.replace 会在目标文件被扫描器/同步客户端短暂占用时抛 WinError 5，
实测每约 10 次全量测试撞 1 次、重试即成功。这里用注入的 PermissionError 固化契约，
不依赖操作系统真的撞上。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from twilight.core import atomic


def test_transient_permission_error_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "state.yaml"
    target.write_bytes(b"old")
    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src: object, dst: object) -> None:
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "拒绝访问", str(dst))
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(atomic.os, "replace", flaky_replace)
    monkeypatch.setattr(atomic, "REPLACE_BACKOFF_SECONDS", 0.0)
    atomic.atomic_write_bytes(target, b"new")
    assert target.read_bytes() == b"new"
    assert calls["n"] == 3


def test_persistent_permission_error_is_not_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真被长期占用时必须抛出来：这里的"写成功"是 manifest/水位线的唯一真相。"""

    def always_denied(src: object, dst: object) -> None:
        raise PermissionError(13, "拒绝访问", str(dst))

    monkeypatch.setattr(atomic.os, "replace", always_denied)
    monkeypatch.setattr(atomic, "REPLACE_BACKOFF_SECONDS", 0.0)
    with pytest.raises(PermissionError):
        atomic.atomic_write_bytes(tmp_path / "state.yaml", b"new")
