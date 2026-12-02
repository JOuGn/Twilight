"""取数源协议：所有适配器只被 data 层导入，业务代码看不到具体库。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol, runtime_checkable

import polars as pl

BARS_COLUMNS = [
    "symbol",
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
    "pct_chg",
    "is_st",
]

INSTRUMENT_COLUMNS = ["symbol", "name", "ipo_date", "out_date", "status"]

ADJUST_COLUMNS = ["symbol", "effective_date", "fore_factor", "back_factor", "adjust_factor"]

# 日内分钟/小时线：与日线共用 symbol + OHLCV 语义，多出定位一根 bar 的两个键。
# datetime 统一存 bar 的右端时刻（右标），iFinD 的 60 分钟线本身就是右标（实测返回
# 10:30 / 11:30 / 14:00 / 15:00），而它的 1 分钟线是左标（09:30 起）——若要引入更细周期，
# 必须在适配器里先归一到右标，不能把两种标签口径混进同一列。
INTRADAY_COLUMNS = [
    "symbol",
    "date",
    "datetime",
    "interval",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "turn",
    "pct_chg",
]


@runtime_checkable
class BarsSource(Protocol):
    """日线行情源。返回的 DataFrame 列顺序必须是 BARS_COLUMNS。"""

    name: str

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame: ...

    def fetch_calendar(self, start: date, end: date) -> list[date]: ...

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame: ...


@runtime_checkable
class IntradayBarsSource(Protocol):
    """日内定周期行情源。一次请求覆盖一批票的当日全部 bar。

    与 BarsSource 的关键差别是取数边界：iFinD 的高频工具没有日期参数，
    只能拿到"当前交易日"，因此这里不接 start/end，作业侧靠日级水位线累积。
    """

    name: str

    def fetch_intraday(self, symbols: Sequence[str]) -> pl.DataFrame: ...


@runtime_checkable
class CorporateActionSource(Protocol):
    """公司行为源：除权除息日与复权因子。"""

    def fetch_adjust_factors(self, symbol: str, start: date, end: date) -> pl.DataFrame: ...
