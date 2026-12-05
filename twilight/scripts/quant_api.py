"""量化看板只读 API（stdlib HTTP + psycopg，零新增依赖）。

契约（规格书 §3）::

    GET /api/series/{code}?range=5y
    -> {code,name,start,end,dates,nav,ret,factors}
    ETag + If-None-Match(304)

数据源：Twilight PG 的 ``md.equity_daily_bars`` 与 ``research.factor_values``。
``code`` 接受 ``SH600066`` 或 ``600066.SH`` 两种写法。数组与 dates 等长，
缺失值为 null（禁补 0）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

RANGES = {"1y": 1, "3y": 3, "5y": 5}
_CODE_RE = re.compile(r"^(?:([A-Z]{2})(\d{6})|(\d{6})\.([A-Z]{2}))$")


def normalize_code(code: str) -> str | None:
    m = _CODE_RE.match(code.strip().upper())
    if not m:
        return None
    if m.group(1):
        return code.strip().upper()
    return f"{m.group(4)}{m.group(3)}"


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def build_series(
    code: str,
    bars: list[tuple[Any, float]],
    factors: list[tuple[str, Any, float | None]],
) -> dict[str, Any]:
    """bars=(trade_date, close) 升序；factors=(name, trade_date, value)。"""
    dates = [_iso(d) for d, _ in bars]
    closes = [float(c) for _, c in bars]
    if not closes:
        return {"code": code, "name": code, "start": None, "end": None, "dates": [], "nav": [], "ret": [], "factors": {}}
    base = closes[0] or 1.0
    nav = [round(c / base, 6) for c in closes]
    ret = [0.0]
    for prev, cur in zip(closes, closes[1:]):
        ret.append(round(cur / prev - 1, 6) if prev else None)
    index = {d: i for i, d in enumerate(dates)}
    series: dict[str, list[float | None]] = {}
    for name, d, value in factors:
        arr = series.setdefault(name, [None] * len(dates))
        i = index.get(_iso(d))
        if i is not None and value is not None:
            arr[i] = float(value)
    return {
        "code": code,
        "name": code,
        "start": dates[0],
        "end": dates[-1],
        "dates": dates,
        "nav": nav,
        "ret": ret,
        "factors": series,
    }


def fetch_series(dsn: str, symbol: str, years: int) -> dict[str, Any]:
    import psycopg

    since = date.today() - timedelta(days=365 * years + 5)
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT trade_date, close
            FROM md.equity_daily_bars
            WHERE symbol = %s AND trade_date >= %s
            ORDER BY trade_date
            """,
            (symbol, since),
        )
        bars = cur.fetchall()
        cur.execute(
            """
            SELECT factor_name, trade_date, value
            FROM research.factor_values
            WHERE symbol = %s AND trade_date >= %s
            ORDER BY factor_name, trade_date
            """,
            (symbol, since),
        )
        factors = cur.fetchall()
    return build_series(symbol, bars, factors)


def etag_of(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return '"' + hashlib.sha256(raw).hexdigest()[:32] + '"'


class Handler(BaseHTTPRequestHandler):
    server_version = "quant-api/0.1"
    dsn = ""

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        pass

    def _send(self, code: int, body: bytes, headers: dict[str, str]) -> None:
        self.send_response(code)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path == "/health":
            return self._send(200, b'{"status":"ok"}', {"Content-Type": "application/json"})
        m = re.match(r"^/api/series/([^/]+)$", url.path)
        if not m:
            return self._send(404, b'{"detail":"not found"}', {"Content-Type": "application/json"})
        symbol = normalize_code(m.group(1))
        if symbol is None:
            return self._send(400, b'{"detail":"bad code"}', {"Content-Type": "application/json"})
        rng = (parse_qs(url.query).get("range") or ["5y"])[0]
        if rng not in RANGES:
            return self._send(400, b'{"detail":"bad range"}', {"Content-Type": "application/json"})
        try:
            payload = fetch_series(self.dsn, symbol, RANGES[rng])
        except Exception as exc:  # noqa: BLE001
            body = json.dumps({"detail": f"{type(exc).__name__}: {exc}"[:200]}, ensure_ascii=False).encode()
            return self._send(503, body, {"Content-Type": "application/json"})
        tag = etag_of(payload)
        headers = {"Content-Type": "application/json; charset=utf-8", "ETag": tag, "Cache-Control": "no-cache"}
        if self.headers.get("If-None-Match") == tag:
            return self._send(304, b"", headers)
        self._send(200, json.dumps(payload, ensure_ascii=False).encode(), headers)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    dsn = os.environ.get("TWILIGHT_PG_DSN", "").strip()
    if not dsn:
        print("CONFIG_ERROR TWILIGHT_PG_DSN missing", flush=True)
        return 2
    Handler.dsn = dsn
    srv = ThreadingHTTPServer((args.addr, args.port), Handler)
    print(f"QUANT_API_LISTEN {args.addr}:{args.port}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
