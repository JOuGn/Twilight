"""ServerChan 3 push client with bounded retries and secret-safe errors."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.request import Request, urlopen

from twilight.data.contracts import NotificationMessage

Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]
Sleep = Callable[[float], None]


class Sender(Protocol):
    def send(self, message: NotificationMessage) -> SendResult: ...


@dataclass(frozen=True)
class SendResult:
    success: bool
    code: int
    message: str
    attempts: int


class SendError(RuntimeError):
    """A delivery failure whose text never contains credentials or endpoint URLs."""


def _default_transport(
    url: str,
    headers: dict[str, str],
    body: bytes,
    timeout: float,
) -> tuple[int, bytes]:
    request = Request(url, data=body, headers=headers, method="POST")
    with urlopen(request, timeout=timeout) as response:
        return int(response.status), response.read()


class ServerChanClient:
    def __init__(
        self,
        send_key: str | None = None,
        *,
        transport: Transport | None = None,
        sleep: Sleep = time.sleep,
        timeout: float = 10.0,
        max_attempts: int = 3,
    ) -> None:
        key = (send_key if send_key is not None else os.getenv("SERVERCHAN_SENDKEY", "")).strip()
        if not key:
            raise SendError("未配置 SERVERCHAN_SENDKEY")
        match = re.fullmatch(r"sctp(\d+)t[A-Za-z0-9_-]+", key, flags=re.IGNORECASE)
        if match is None:
            raise SendError("SERVERCHAN_SENDKEY 格式无效")
        if not 1 <= max_attempts <= 3:
            raise ValueError("max_attempts 必须在 1 到 3 之间")
        if timeout <= 0:
            raise ValueError("timeout 必须为正数")
        self._send_key = key
        self._uid = match.group(1)
        self._transport = transport or _default_transport
        self._sleep = sleep
        self._timeout = timeout
        self._max_attempts = max_attempts

    def send(self, message: NotificationMessage) -> SendResult:
        endpoint = f"https://{self._uid}.push.ft07.com/send/{self._send_key}.send"
        payload: dict[str, Any] = {
            "title": message.title,
            "desp": message.desp,
            "short": message.short,
            "tags": message.tags,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        last_error = "Server酱请求失败或超时"

        for attempt in range(1, self._max_attempts + 1):
            try:
                status, response_body = self._transport(
                    endpoint, headers, body, self._timeout
                )
            except Exception:
                pass
            else:
                if 200 <= status < 300:
                    try:
                        result = json.loads(response_body.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        last_error = "Server酱响应格式无效"
                    else:
                        if not isinstance(result, dict):
                            last_error = "Server酱响应格式无效"
                        else:
                            code = result.get("code")
                            if type(code) is int and code == 0:
                                return SendResult(True, 0, "发送成功", attempt)
                            if isinstance(code, int):
                                last_error = f"Server酱业务失败 code={code}"
                            else:
                                last_error = "Server酱响应缺少有效 code"
                else:
                    last_error = f"Server酱 HTTP 状态异常 status={status}"

            if attempt < self._max_attempts:
                self._sleep(2 ** (attempt - 1))

        raise SendError(f"{last_error}（已尝试 {self._max_attempts} 次）")


__all__ = ["SendError", "SendResult", "ServerChanClient", "Sender"]
