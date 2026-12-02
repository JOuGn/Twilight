"""原子写入原语。

先写同目录临时文件并 fsync，再用 os.replace 落到目标路径。Windows 上同卷的
os.replace 是原子的，因此读者只会看到旧文件或新文件，不会看到写了一半的内容。
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

# Windows 上 os.replace 偶发 WinError 5：目标文件被扫描器/索引器/同步客户端
# 短暂以「不共享删除」方式打开时，MoveFileEx 会被拒。实测在 pytest 临时目录里
# 约每 10 次全量测试撞 1 次，且重试即成功 —— 这是外部瞬时句柄竞争，不是逻辑错误。
# 重试次数与退避刻意保守：真被长期占用（真错误）时仍要抛出来，不能被吞掉。
REPLACE_RETRIES = 5
REPLACE_BACKOFF_SECONDS = 0.05


def _replace_with_retry(tmp: Path, path: Path) -> None:
    for attempt in range(1, REPLACE_RETRIES + 1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == REPLACE_RETRIES:
                raise
            time.sleep(REPLACE_BACKOFF_SECONDS * attempt)


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    """把 payload 原子地写到 path（父目录自动创建）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f"{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        _replace_with_retry(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
