"""baostock 适配器的口径转换测试：不联网，用假 result 对象。"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from twilight.data.sources.baostock import BaostockSource, _to_frame
from twilight.data.sources.base import BARS_COLUMNS


class FakeResult:
    """模仿 baostock 的游标接口：字段值全是字符串，空串表示无值。"""

    def __init__(self, fields: list[str], rows: list[list[str]], error_code: str = "0") -> None:
        self.fields = fields
        self.error_code = error_code
        self.error_msg = "" if error_code == "0" else "接口错误"
        self._rows = rows
        self._index = -1

    def next(self) -> bool:
        self._index += 1
        return self._index < len(self._rows)

    def get_row_data(self) -> list[str]:
        return self._rows[self._index]


class FakeBaostock:
    """只实现适配器用到的调用，并记录参数以便断言。"""

    def __init__(
        self,
        *,
        bars: FakeResult | None = None,
        calendar: FakeResult | None = None,
        basic: FakeResult | None = None,
    ) -> None:
        self.bars = bars or FakeResult(["date"], [])
        self.calendar = calendar or FakeResult(["calendar_date", "is_trading_day"], [])
        self.basic = basic or FakeResult(["code"], [])
        self.bar_calls: list[tuple[str, dict[str, str]]] = []

    def query_history_k_data_plus(self, code: str, fields: str, **kwargs: str) -> FakeResult:
        self.bar_calls.append((code, {"fields": fields, **kwargs}))
        return self.bars

    def query_trade_dates(self, **kwargs: str) -> FakeResult:
        self.calendar_kwargs = kwargs
        return self.calendar

    def query_stock_basic(self) -> FakeResult:
        return self.basic


@pytest.fixture
def attach(monkeypatch: pytest.MonkeyPatch):
    """把假模块注入会话守卫，返回 (source, fake) 的构造函数。"""

    def _attach(fake: FakeBaostock) -> BaostockSource:
        src = BaostockSource()
        monkeypatch.setattr(src, "_session", lambda: fake)
        return src

    return _attach


def _bars_result() -> FakeResult:
    fields = [
        "date", "open", "high", "low", "close", "preclose",
        "volume", "amount", "turn", "tradestatus", "pctChg", "isST",
    ]
    rows = [
        ["1999-11-10", "73.00", "73.00", "73.00", "73.00", "",
         "32999644", "2408976784.00", "0.5", "1", "0", "0"],
        ["1999-11-11", "73.00", "74.00", "72.00", "74.00", "73.00",
         "", "", "0.0", "0", "-1.35", "0"],
    ]
    return FakeResult(fields, rows)


def test_to_frame_converts_empty_string_to_null() -> None:
    df = _to_frame(
        ["date", "close", "volume"],
        [["2024-01-02", "9.70", ""], ["2024-01-03", "", "100"]],
    )
    assert df["close"][1] is None
    assert df["volume"][0] is None
    assert df.schema["date"] == pl.Date
    assert df.schema["close"] == pl.Float64
    assert df.schema["volume"] == pl.Float64


def test_to_frame_rejects_non_numeric_garbage() -> None:
    with pytest.raises(Exception, match="conversion"):
        _to_frame(["date", "close"], [["2024-01-02", "N/A"]])


def test_fetch_bars_requests_unadjusted_prices(attach) -> None:
    fake = FakeBaostock(bars=_bars_result())
    df = attach(fake).fetch_bars("600000.SH", date(1999, 11, 1), date(1999, 11, 30))

    code, params = fake.bar_calls[0]
    assert code == "sh.600000"
    assert params["adjustflag"] == "3"
    assert params["frequency"] == "d"
    assert params["start_date"] == "1999-11-01"
    assert params["end_date"] == "1999-11-30"

    assert df.columns == BARS_COLUMNS
    assert df["symbol"].to_list() == ["SH600000", "SH600000"]
    assert df["close"].to_list() == [73.0, 74.0]
    assert df["pct_chg"].to_list() == [0.0, -1.35]
    assert df["tradestatus"].to_list() == [1, 0]
    assert df["volume"][1] is None


def test_fetch_bars_raises_on_error_code(attach) -> None:
    src = attach(FakeBaostock(bars=FakeResult(["date"], [], error_code="10001")))
    with pytest.raises(RuntimeError, match="error_code=10001"):
        src.fetch_bars("SH600000", date(2024, 1, 1), date(2024, 1, 5))


def test_fetch_bars_without_login_is_refused() -> None:
    with pytest.raises(RuntimeError, match="会话未打开"):
        BaostockSource().fetch_bars("SH600000", date(2024, 1, 1), date(2024, 1, 5))


def test_fetch_calendar_keeps_only_trade_days(attach) -> None:
    fake = FakeBaostock(
        calendar=FakeResult(
            ["calendar_date", "is_trading_day"],
            [["2024-01-01", "0"], ["2024-01-02", "1"], ["2024-01-03", "1"]],
        )
    )
    src = attach(fake)
    assert src.fetch_calendar(date(2024, 1, 1), date(2024, 1, 3)) == [
        date(2024, 1, 2),
        date(2024, 1, 3),
    ]
    assert fake.calendar_kwargs == {
        "start_date": "2024-01-01",
        "end_date": "2024-01-03",
    }


def test_fetch_instruments_keeps_stocks_only(attach) -> None:
    fields = ["code", "code_name", "ipoDate", "outDate", "type", "status"]
    fake = FakeBaostock(
        basic=FakeResult(
            fields,
            [
                ["sh.600000", "浦发银行", "1999-11-10", "", "1", "1"],
                ["sz.000001", "平安银行", "1991-04-03", "", "1", "1"],
                ["sh.510300", "沪深300ETF", "2012-05-28", "", "5", "1"],
                ["sh.600001", "退市股", "1998-01-22", "2010-01-01", "1", "0"],
            ],
        )
    )
    df = attach(fake).fetch_instruments()

    assert df.columns == ["symbol", "name", "ipo_date", "out_date", "status"]
    assert df["symbol"].to_list() == ["SH600000", "SH600001", "SZ000001"]
    listed = df.filter(pl.col("symbol") == "SH600000")
    assert listed["ipo_date"][0] == date(1999, 11, 10)
    assert listed["out_date"][0] is None
    assert df.filter(pl.col("symbol") == "SH600001")["out_date"][0] == date(2010, 1, 1)


def test_fetch_instruments_listed_only_drops_delisted(attach) -> None:
    """退市票不进票池：留着它们，覆盖度计划会永远挂着取不到数的缺口。"""
    fields = ["code", "code_name", "ipoDate", "outDate", "type", "status"]
    fake = FakeBaostock(
        basic=FakeResult(
            fields,
            [
                ["sh.600000", "浦发银行", "1999-11-10", "", "1", "1"],
                ["sh.600001", "退市股", "1998-01-22", "2010-01-01", "1", "0"],
                # 当日后才退市：仍算在市
                ["sz.000002", "将退市", "1999-01-01", "2026-12-31", "1", "1"],
                # out_date 脏值退化成 null：按在市处理，宁可多问一次
                ["sz.000003", "脏日期", "1999-01-01", "not-a-date", "1", "1"],
            ],
        )
    )
    df = attach(fake).fetch_instruments(listed_only=True, as_of=date(2026, 11, 5))
    assert df["symbol"].to_list() == ["SH600000", "SZ000002", "SZ000003"]

