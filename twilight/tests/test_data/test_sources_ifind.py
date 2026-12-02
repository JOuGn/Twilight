"""iFinD 适配器单测：不联网，用 2026-11-04 实测抓到的真实应答原文当 fixture。

这些字符串是从 .work/probe_*.json 里逐字抄下来的，包含三个必须被覆盖的陷阱：
表头列序与请求顺序不一致、数值带"亿/万"量级串、非交易日行用制表符占位。
"""

from __future__ import annotations

import json
from datetime import date

import polars as pl
import pytest

from twilight.config import IfindConfig
from twilight.data.sources import ifind
from twilight.data.sources.base import BARS_COLUMNS, INTRADAY_COLUMNS

# ─── 真实应答原文 ─────────────────────────────────────────────────────────────

DAILY_ANSWER = (
    "|证券代码|证券简称|日期|最高价（单位：元）|最低价（单位：元）|开盘价（单位：元）|收盘价"
    "|成交额（单位：元）|换手率（单位：%）|成交量|\n"
    "|---|---|---|---|---|---|---|---|---|---|\n"
    "|000001.SZ|平安银行|20260930|11.65|11.33|11.36|11.57|12.0581亿|0.5387|1.0454亿|\n"
    "|600519.SH|贵州茅台|20260930|1268.0|1236.05|1239.53|1258.62|47.9725亿|0.3066|383.3098万|\n"
    "|000001.SZ|平安银行|20260929|11.41|11.28|11.3|11.35|7.8463亿|0.3561|6909.7909万|\n"
    "|000001.SZ|平安银行|20260927|\t|\t|\t|11.3|\t|\t|\t|\n"
    "|000001.SZ|平安银行|20260926|\t|\t|\t|11.3|\t|\t|\t|\n"
)

# 实测截断话术：找到 157 条只给 100 条，且不报错
TRUNCATED_ANSWER = "为您找到157条数据，以下为部分数据：\n" + DAILY_ANSWER

HIGHFREQ_TABLES = [
    ["证券代码", "证券简称", "time", "开盘价", "最高价", "最低价", "收盘价", "成交量", "成交额"],
    ["600519.SH", "贵州茅台", "2026-11-04 10:30", "1470", "1480.6", "1452.8", "1458",
     "2368390", "3469711600"],
    ["600519.SH", "贵州茅台", "2026-11-04 11:30", "1458", "1472", "1456.08", "1469.67",
     "765533", "1120924600"],
    ["000001.SZ", "平安银行", "2026-11-04 10:30", "11.75", "11.86", "11.69", "11.74",
     "55679784", "654961790"],
    ["000001.SZ", "平安银行", "2026-11-04 11:30", "11.73", "11.81", "11.73", "11.78",
     "21793696", "256568620"],
]


def envelope(payload: dict) -> dict:
    """把业务 payload 包成 skill 的 MCP 信封。"""
    return {
        "ok": True,
        "status_code": 200,
        "data": {"result": {"content": [{"type": "text", "text": json.dumps(payload)}]}},
    }


def performance_envelope(answer: str) -> dict:
    return envelope({"code": 1, "msg": "success", "data": {"answer": answer}})


def highfreq_envelope(tables: list[list[str]]) -> dict:
    return envelope({"code": 1, "msg": "success", "data": {"tables": tables}})


def make_config(**over: object) -> IfindConfig:
    base: dict[str, object] = {
        "rate_limit_per_second": 0.0,
        "retry_attempts": 3,
        "highfreq_max_symbols": 10,
        "highfreq_interval_minutes": 60,
    }
    base.update(over)
    return IfindConfig(**base)  # type: ignore[arg-type]


class FakeCalendar:
    def __init__(self, days: list[date]) -> None:
        self.days = days

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        return [d for d in self.days if start <= d <= end]


def hourly_source(tables: list[list[str]]) -> ifind.IfindHourlySource:
    client = ifind.IfindClient(
        make_config(), transport=lambda *_a: highfreq_envelope(tables)
    )
    return ifind.IfindHourlySource(client)


# ─── 数值与表头解析 ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("12.0581亿", 1_205_810_000.0),
        ("383.3098万", 3_833_098.0),
        ("1.0454亿", 104_540_000.0),
        ("0.5387", 0.5387),
        ("1,234.5", 1234.5),
        ("1.9383%", 1.9383),
        ("\t", None),
        ("", None),
        ("-", None),
        ("—", None),
        ("abc", None),
    ],
)
def test_to_float_reads_display_units(cell: str, expected: float | None) -> None:
    """用 approx：`1.0454 * 1e8` 的浮点表示是 104540000.00000001，不是解析缺陷。

    iFinD 的量额本来就是四舍五入后的显示值（见 canonical 模块注释第 4 条），
    在这里追二进制精确没有意义。
    """
    if expected is None:
        assert ifind.to_float(cell) is None
    else:
        assert ifind.to_float(cell) == pytest.approx(expected, rel=1e-12)


def test_header_units_are_stripped_so_column_names_match() -> None:
    assert ifind.clean_header("最高价（单位：元）") == "最高价"
    assert ifind.clean_header("成交额(单位：元)") == "成交额"


def test_markdown_parser_is_position_independent() -> None:
    """实测列序是 最高/最低/开盘，与请求顺序不同 —— 解析必须按列名。"""
    header, rows = ifind.parse_markdown_table(DAILY_ANSWER)
    assert header[:4] == ["证券代码", "证券简称", "日期", "最高价"]
    assert len(rows) == 5


def test_truncation_marker_detected() -> None:
    assert ifind.is_truncated(TRUNCATED_ANSWER) is True
    assert ifind.is_truncated(DAILY_ANSWER) is False


# ─── 客户端信封与重试 ─────────────────────────────────────────────────────────


def test_client_unwraps_double_envelope() -> None:
    client = ifind.IfindClient(make_config(), transport=lambda *_a: performance_envelope("x"))
    assert client.call("stock", "get_stock_performance", {"query": "x"})["data"]["answer"] == "x"


def test_client_raises_on_business_error_code() -> None:
    def transport(_s: str, _t: str, _p: dict) -> dict:
        return envelope({"code": -1, "msg": "密钥无效", "data": {}})

    client = ifind.IfindClient(make_config(), transport=transport)
    with pytest.raises(ifind.IfindAPIError, match="密钥无效"):
        client.call("stock", "get_stock_performance", {"query": "x"})


def test_client_retries_transport_error_with_backoff() -> None:
    calls: list[int] = []
    slept: list[float] = []

    def transport(_s: str, _t: str, _p: dict) -> dict:
        calls.append(1)
        if len(calls) < 3:
            raise ifind.IfindTransportError("桥接退出码 1")
        return highfreq_envelope(HIGHFREQ_TABLES)

    client = ifind.IfindClient(make_config(), transport=transport, sleeper=slept.append)
    frame = ifind.IfindHourlySource(client).fetch_intraday(["SH600519"])
    assert len(calls) == 3
    assert slept == [1.0, 2.0]
    assert frame.height == 4


def test_client_gives_up_after_retry_budget() -> None:
    def transport(_s: str, _t: str, _p: dict) -> dict:
        return {"ok": False, "status_code": 503, "data": {}}

    client = ifind.IfindClient(
        make_config(retry_attempts=2), transport=transport, sleeper=lambda _x: None
    )
    with pytest.raises(ifind.IfindTransportError, match="503"):
        client.call("stock", "get_stock_performance", {"query": "x"})


# ─── 日线源 ───────────────────────────────────────────────────────────────────


def daily_source(
    answer: str, *, days: list[date] | None = None
) -> tuple[ifind.IfindDailySource, list[dict]]:
    seen: list[dict] = []

    def transport(_server: str, tool: str, params: dict) -> dict:
        assert tool == "get_stock_performance"
        seen.append(params)
        return performance_envelope(answer)

    cal = days or [date(2026, 9, 28), date(2026, 9, 29), date(2026, 9, 30)]
    src = ifind.IfindDailySource(
        ifind.IfindClient(make_config(), transport=transport),
        calendar_source=FakeCalendar(cal),
    )
    return src, seen


def test_fetch_bars_lands_the_unified_bars_schema() -> None:
    src, seen = daily_source(DAILY_ANSWER)
    df = src.fetch_bars("SZ000001", date(2026, 9, 28), date(2026, 9, 30))

    assert df.columns == BARS_COLUMNS
    assert df.schema["tradestatus"] == pl.Int64
    assert df.schema["is_st"] == pl.Int64
    assert df.schema["date"] == pl.Date
    # query 里必须写绝对日期区间：工具 schema 明确禁止动态相对日期
    assert "20260928-20260930" in seen[0]["query"]

    row = df.filter(pl.col("symbol") == "SZ000001").sort("date").to_dicts()[-1]
    assert row["date"] == date(2026, 9, 30)
    assert row["open"] == pytest.approx(11.36)
    assert row["high"] == pytest.approx(11.65)
    assert row["close"] == pytest.approx(11.57)
    assert row["volume"] == pytest.approx(104_540_000.0)
    assert row["amount"] == pytest.approx(1_205_810_000.0)
    assert row["turn"] == pytest.approx(0.5387)
    assert row["tradestatus"] is None
    assert row["is_st"] is None


def test_fetch_bars_drops_placeholder_and_out_of_window_rows() -> None:
    """0926/0927 是非交易日占位行（只有收盘价），0928 起才算窗口。"""
    src, _seen = daily_source(DAILY_ANSWER, days=[date(2026, 9, 29), date(2026, 9, 30)])
    df = src.fetch_bars("SZ000001", date(2026, 9, 29), date(2026, 9, 30))
    assert df["date"].to_list() == [date(2026, 9, 29), date(2026, 9, 30)]


def test_fetch_bars_never_lands_sampled_rows() -> None:
    """服务端静默抽样时必须抛，不能把 100 行抽样当成完整序列入库。"""
    src, _seen = daily_source(TRUNCATED_ANSWER, days=[date(2026, 9, 28)])
    # 窗口不可再分（单日）仍被截断 -> 直接失败
    with pytest.raises(ifind.IfindTruncatedError):
        src.fetch_bars("SZ000001", date(2026, 9, 28), date(2026, 9, 28))


def test_fetch_bars_splits_when_window_exceeds_row_cap() -> None:
    """窗口交易日数超过预算时按日历切块，逐块请求，避免触发 100 行抽样。"""
    days = [date(2026, 1, 1 + d) for d in range(1, 29)]
    src, seen = daily_source(DAILY_ANSWER, days=days)
    src.days_per_request = 10
    src.fetch_bars("SZ000001", days[0], days[-1])
    assert len(seen) == 3  # 28 天 / 10 -> 10 + 10 + 8


# ─── 日内源 ───────────────────────────────────────────────────────────────────


def test_intraday_frame_keeps_right_label_and_canonical_symbol() -> None:
    src = hourly_source(HIGHFREQ_TABLES)
    df = src.fetch_intraday(["SH600519", "SZ000001"])

    assert df.columns == INTRADAY_COLUMNS
    assert df["symbol"].to_list() == ["SH600519", "SH600519", "SZ000001", "SZ000001"]
    assert df["interval"].unique().to_list() == ["60m"]
    # 右标：09:30-10:30 这根标 10:30（实测口径）
    first = df.filter(pl.col("symbol") == "SH600519")["datetime"].to_list()[0]
    assert first.strftime("%H:%M") == "10:30"
    assert df.filter(pl.col("symbol") == "SH600519")["volume"].to_list()[0] == 2_368_390.0
    assert df.schema["datetime"] == pl.Datetime("us")


def test_expected_bar_times_matches_observed_labels() -> None:
    """这个断言把口径钉在实测值上：60 分钟线一天就是这 4 根右标 bar。"""
    assert ifind.expected_bar_times(60) == ["10:30", "11:30", "14:00", "15:00"]
    assert len(ifind.expected_bar_times(5)) == 48


@pytest.mark.parametrize("interval", [7, 90, 0])
def test_expected_bar_times_rejects_intervals_that_cross_sessions(interval: int) -> None:
    with pytest.raises(ValueError):
        ifind.expected_bar_times(interval)


def test_batches_respect_server_side_symbol_cap() -> None:
    src = hourly_source([])
    batches = src.batches([f"SH6000{i:02d}" for i in range(23)])
    assert [len(b) for b in batches] == [10, 10, 3]


def test_fetch_intraday_refuses_oversized_batch() -> None:
    src = hourly_source([])
    with pytest.raises(ValueError, match="上限"):
        src.fetch_intraday([f"SH6000{i:02d}" for i in range(11)])


def test_intraday_parser_rejects_missing_time_column() -> None:
    broken = [["证券代码", "证券简称", "开盘价"], ["600519.SH", "贵州茅台", "1470"]]
    src = hourly_source(broken)
    with pytest.raises(ifind.IfindAPIError, match="time"):
        src.fetch_intraday(["SH600519"])


# ─── 代码归一 ─────────────────────────────────────────────────────────────────


def test_to_ifind_and_normalize_round_trip() -> None:
    from twilight.data.sources.symbols import normalize, to_ifind

    assert to_ifind("SH600519") == "600519.SH"
    assert to_ifind("BJ920799") == "920799.BJ"
    # 实测陷阱：请求 830799.BJ 返回 920799.BJ，两者 normalize 后不是同一个 symbol
    assert normalize("920799.BJ") == "BJ920799"
    assert normalize("830799.BJ") == "BJ830799"
