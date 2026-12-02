"""baostock 适配器。

2026-10-03 实测：可回溯到个股上市日（sh.600000 从 1999-11-10 起），日线字段含
`amount/turn/isST/tradestatus/preclose`；单票全区间一次请求 3-15 秒；
`query_stock_basic` 只有 sh/sz 前缀，不含北交所。

同日全量回填实测：会话会因网络中断整体失效（error_code=10002007 网络接收错误），
失效后每次调用都是瞬时返回，所以这里必须自动重登重试，否则剩余票会被逐票空转标记失败。
"""

from __future__ import annotations

import socket
import time
from collections.abc import Callable
from datetime import date
from typing import Any, Self

import polars as pl

from twilight.core.logger import logger
from twilight.data.sources.base import (
    ADJUST_COLUMNS,
    BARS_COLUMNS,
    INSTRUMENT_COLUMNS,
)
from twilight.data.sources.symbols import normalize, to_baostock

RECONNECT_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (2.0, 8.0, 20.0)
# baostock 建连时不设 socket 超时，连接半死时 recv 会永久阻塞（2026-10-03 全量回填卡死 13.4 小时）。
# 观测到的全区间单票响应最长约 15 秒，120 秒既留足余量又能把死等变成可重试的异常。
READ_TIMEOUT_SECONDS = 120


class SessionNotOpenError(RuntimeError):
    """没登录就调用：属于用法错误，不能当成网络故障去重连。"""

BAR_FIELDS = [
    "date",
    "open",
    "high",
    "low",
    "close",
    "preclose",
    "volume",
    "amount",
    "turn",
    "tradestatus",
    "pctChg",
    "isST",
]
_RENAMES = {
    "pctChg": "pct_chg",
    "isST": "is_st",
    "code": "symbol",
    "code_name": "name",
    "ipoDate": "ipo_date",
    "outDate": "out_date",
    "dividOperateDate": "effective_date",
    "foreAdjustFactor": "fore_factor",
    "backAdjustFactor": "back_factor",
    "adjustFactor": "adjust_factor",
}
_FLOAT_FIELDS = [
    "open",
    "high",
    "low",
    "close",
    "preclose",
    "volume",
    "amount",
    "turn",
    "pct_chg",
    "fore_factor",
    "back_factor",
    "adjust_factor",
]
_INT_FIELDS = ["tradestatus", "is_st"]
# 值 = 解析失败是否报错；out_date 允许脏值退化成 null
_DATE_FIELDS: dict[str, bool] = {
    "date": True,
    "ipo_date": True,
    "out_date": False,
    "effective_date": True,
}


def _raise_for_result(result: Any) -> None:
    if result.error_code != "0":
        raise RuntimeError(
            f"baostock 调用失败: error_code={result.error_code} msg={result.error_msg}"
        )


def _drain(result: Any) -> tuple[list[str], list[list[str]]]:
    _raise_for_result(result)
    rows: list[list[str]] = []
    while result.next():
        rows.append(result.get_row_data())
    return list(result.fields), rows


def _to_frame(fields: list[str], rows: list[list[str]]) -> pl.DataFrame:
    """空串一律转 null（baostock 停牌/退市行的 volume、amount 就是空串，不能当 0）。

    列类型显式声明成 Utf8：零行结果若不声明会退化成 Null dtype，后续按字符串解析日期会直接报错。
    """
    columns = [_RENAMES.get(f, f) for f in fields]
    data = [[None if value == "" else value for value in row] for row in rows]
    df = pl.DataFrame(data, schema={c: pl.Utf8 for c in columns}, orient="row")
    for name in _FLOAT_FIELDS:
        if name in df.columns:
            df = df.with_columns(pl.col(name).cast(pl.Float64, strict=True))
    for name in _INT_FIELDS:
        if name in df.columns:
            df = df.with_columns(pl.col(name).cast(pl.Int64, strict=True))
    for name, strict in _DATE_FIELDS.items():
        if name in df.columns:
            df = df.with_columns(pl.col(name).str.to_date(strict=strict))
    return df


class BaostockSource:
    """baostock 日线与主档适配器。用 with 语句管理登录会话。"""

    name = "baostock"

    def __init__(self) -> None:
        self._open = False
        # 是否成功建立过会话：区分「没在 with 里用」(用法错误，快速失败) 和
        # 「建立过但断线重连也失败」(可恢复，下一票要继续尝试登录)，见 2026-10-04 熔断误报
        self._established = False

    def __enter__(self) -> Self:
        self.login()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.logout()
        self._established = False

    def login(self) -> None:
        import baostock as bs

        # 必须在 bs.login() 之前设：baostock 自己建 socket 不带超时，超时后 recv 抛 socket.timeout，
        # 才会走下面的重登重试，而不是像 2026-10-03 那次静默阻塞 13 小时。
        socket.setdefaulttimeout(READ_TIMEOUT_SECONDS)
        login = bs.login()
        if login.error_code != "0":
            raise RuntimeError(f"baostock 登录失败: {login.error_code} {login.error_msg}")
        self._open = True
        self._established = True

    def logout(self) -> None:
        import baostock as bs

        bs.logout()
        self._open = False

    def _reconnect(self) -> None:
        """失效会话先 logout 再 login；logout 本身失败无所谓，重点是拿到新连接。"""
        try:
            self.logout()
        except Exception as exc:
            logger.warning(f"baostock logout 失败，继续重登: {type(exc).__name__}")
        self.login()

    def _session(self) -> Any:
        if not self._open:
            if not self._established:
                raise SessionNotOpenError(
                    "baostock 会话未打开，请在 `with BaostockSource() as src:` 中调用"
                )
            # 建立过会话说明调用方确实在用 with；这里重登是断线自愈，不是替调用方兜错用法
            logger.warning("baostock 会话已断开，重新登录")
            self.login()
        import baostock as bs

        return bs

    def _query(self, call: Callable[[], Any]) -> tuple[list[str], list[list[str]]]:
        """取数并抽干游标；失败自动重登重试。

        游标可能在 next() 中途才断，所以重试单位是「整个调用 + 抽干」而不是单个 next。
        重试有上限，最终仍失败就抛——静默降级会把缺数据当成停牌存进 raw。
        """
        last: Exception | None = None
        for attempt in range(1, RECONNECT_ATTEMPTS + 1):
            try:
                return _drain(call())
            except SessionNotOpenError:
                raise
            except Exception as exc:
                last = exc
                logger.warning(f"baostock 取数失败（第 {attempt}/{RECONNECT_ATTEMPTS} 次）: {exc}")
                if attempt == RECONNECT_ATTEMPTS:
                    break
                time.sleep(RETRY_BACKOFF_SECONDS[attempt - 1])
                self._reconnect()
        raise RuntimeError(f"baostock 重试 {RECONNECT_ATTEMPTS} 次仍失败: {last}") from last

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        """不复权（adjustflag=3）日线。复权价不入库，读时用因子现算。"""
        fields, rows = self._query(
            lambda: self._session().query_history_k_data_plus(
                to_baostock(symbol),
                ",".join(BAR_FIELDS),
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                frequency="d",
                adjustflag="3",
            )
        )
        df = _to_frame(fields, rows)
        df = df.with_columns(pl.lit(normalize(symbol)).alias("symbol"))
        logger.debug(f"baostock 日线 {symbol}: {start}~{end} {df.height} 行")
        return df.select(BARS_COLUMNS)

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        _, rows = self._query(
            lambda: self._session().query_trade_dates(
                start_date=start.isoformat(), end_date=end.isoformat()
            )
        )
        return [date.fromisoformat(row[0]) for row in rows if len(row) > 1 and row[1] == "1"]

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        """只取股票（type=1）；指数/ETF/可转债不在这条日线链路里。

        listed_only=True 时按 out_date 剔除已退市股票：退市后没有行情，
        留在需求集合里会让覆盖度计划永远挂着一批注定取不到数的"缺口"。
        out_date 解析失败会退化成 null（见 _DATE_FIELDS），这类脏值按在市处理，
        宁可多问一次，也不把还在交易的票误剔。
        """
        fields, rows = self._query(lambda: self._session().query_stock_basic())
        df = _to_frame(fields, rows).filter(pl.col("type") == "1")
        df = df.with_columns(pl.col("symbol").map_elements(normalize, return_dtype=pl.Utf8))
        if listed_only:
            day = as_of or date.today()
            df = df.filter(pl.col("out_date").is_null() | (pl.col("out_date") > day))
        return df.select(INSTRUMENT_COLUMNS).sort("symbol")

    def fetch_adjust_factors(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        """除权除息日与复权因子；因子按 effective_date <= 目标日 做 as-of 取用。"""
        fields, rows = self._query(
            lambda: self._session().query_adjust_factor(
                code=to_baostock(symbol), start_date=start.isoformat(), end_date=end.isoformat()
            )
        )
        df = _to_frame(fields, rows)
        return df.with_columns(pl.lit(normalize(symbol)).alias("symbol")).select(ADJUST_COLUMNS)
