"""能力登记表 + 覆盖度引擎的测试。

这两层是"多源同口径、一起利用、不重复拉"的机制本体：
覆盖度必须从盘上分区反推，配额必须在发请求之前就把计划拦住。
"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from twilight.data.backfill import RAW_DATASET
from twilight.data.canonical import IFIND_RAW_DATASET
from twilight.data.coverage import build_plan, read_coverage, required_rows
from twilight.data.sources.base import BARS_COLUMNS
from twilight.data.sources.registry import (
    BAOSTOCK,
    IFIND,
    WIND,
    Bundle,
    Registry,
    SourceCapability,
    default_priority,
)
from twilight.data.store import PartitionStore

D1 = date(2026, 11, 3)
D2 = date(2026, 11, 4)
CAL = [D1, D2]
UNIVERSE = ["SH600000", "SZ000001", "BJ920799"]


def bars(rows: list[dict[str, object]]) -> pl.DataFrame:
    schema = {
        "symbol": pl.Utf8,
        "date": pl.Date,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "preclose": pl.Float64,
        "volume": pl.Float64,
        "amount": pl.Float64,
        "turn": pl.Float64,
        "tradestatus": pl.Int64,
        "pct_chg": pl.Float64,
        "is_st": pl.Int64,
    }
    filled = [{**dict.fromkeys(BARS_COLUMNS), **r} for r in rows]
    return pl.DataFrame(filled, schema=schema).select(BARS_COLUMNS)


# ─── 登记表 ───────────────────────────────────────────────────────────────────


def test_unverified_sources_cannot_enter_any_plan() -> None:
    """Wind 还没被证实有个股历史通道、额度也没核实，所以它不可能被排进计划。

    这条纪律的价值：把没证实的源排进计划，作业会发一批注定失败的请求；而 iFinD 那种
    5 次/月的额度，失败也照样扣次数。
    """
    reg = Registry()
    assert WIND not in reg.usable()
    assert reg.usable(order_by_priority=True) == [IFIND, BAOSTOCK]
    assert default_priority()["SH"] == ["ifind", "baostock"]
    assert reg.sources_for(["close"], exchange="SH")[0][0].name == "ifind"


def test_priority_flips_as_soon_as_a_source_is_verified() -> None:
    """探针通过、能力与额度被核实之后，Wind 自动接管首位，归并层不用改代码。"""
    wind_usable = SourceCapability(
        name="wind",
        bundles=WIND.bundles,
        exchanges=WIND.exchanges,
        tier=1,
        max_rows_per_call=WIND.max_rows_per_call,
        available=True,
        quota_verified=True,
    )
    reg = Registry(sources={"wind": wind_usable, "ifind": IFIND, "baostock": BAOSTOCK})
    assert default_priority(reg)["SH"] == ["wind", "ifind", "baostock"]


def test_north_exchange_has_no_source_for_the_flag_columns() -> None:
    """北交所的 tradestatus/is_st 是**结构上无源可填**，必须由程序说出来。

    只有 baostock 提供这两列，而它没有北交所；iFinD 的日频应答里也没有。
    这个结论不登记下来，下游算 ST 过滤时只会静默拿到全 null。
    """
    reg = Registry()
    assert set(reg.unfillable_fields(BARS_COLUMNS, exchange="BJ")) == {"tradestatus", "is_st"}
    assert reg.unfillable_fields(BARS_COLUMNS, exchange="SH") == ()


def test_unknown_source_name_is_rejected() -> None:
    with pytest.raises(KeyError, match="未登记的取数源"):
        Registry().get("tushare")


def test_quota_budget_is_a_hard_gate() -> None:
    assert IFIND.budget_error(5) is None
    assert "月度额度 5 次" in IFIND.budget_error(6)  # type: ignore[operator]
    assert BAOSTOCK.budget_error(10_000) is None


def test_bundle_granularity_is_the_unit_of_coverage() -> None:
    """一次调用要么带回整个 bundle，要么什么都没带回，所以成本按 bundle 算。"""
    assert IFIND.bundle_for("bars_core") is not None
    assert IFIND.bundle_for("bars_core").covers(["close", "turn"])  # type: ignore[union-attr]
    assert not IFIND.bundle_for("bars_core").covers(["tradestatus"])  # type: ignore[union-attr]
    # 没登记 iFinD 提供 tradestatus，所以它不会被当成"该由 iFinD 补"的候选
    assert Registry().sources_for(["tradestatus"], exchange="SH")[0][0].name == "baostock"


# ─── 覆盖度 ───────────────────────────────────────────────────────────────────


@pytest.fixture
def store(tmp_path) -> PartitionStore:
    s = PartitionStore(tmp_path / "market")
    ohlc = {"open": 9.9, "high": 10.1, "low": 9.8}
    s.write_partition(
        RAW_DATASET,
        "2026",
        bars([
            {"symbol": "SH600000", "date": D1, "close": 10.0, **ohlc, "tradestatus": 1, "is_st": 0},
            {"symbol": "SZ000001", "date": D1, "close": 11.0, **ohlc, "tradestatus": 1, "is_st": 0},
        ]),
        source="baostock",
    )
    s.write_partition(
        IFIND_RAW_DATASET,
        "2026",
        bars([
            {"symbol": "SH600000", "date": D1, "close": 10.0, **ohlc},
            {"symbol": "SH600000", "date": D2, "close": 10.2, **ohlc},
            {"symbol": "BJ920799", "date": D2, "close": 27.4, **ohlc},
        ]),
        source="ifind",
    )
    return s


def test_coverage_reads_only_anchor_complete_rows(store: PartitionStore) -> None:
    """只有收盘价的占位行不算已覆盖 —— 否则缺口永远是 0，作业会安静地不再补数。"""
    store.write_partition(
        IFIND_RAW_DATASET,
        "2026",
        pl.concat(
            [
                store.scan(IFIND_RAW_DATASET).collect().drop("dt"),
                bars([{"symbol": "SZ000001", "date": D1, "close": None, "open": None,
                       "high": None, "low": None}]),
            ]
        ),
        source="ifind",
    )
    cov = read_coverage(store, IFIND.bundle_for("bars_core"), start=D1, end=D2)  # type: ignore[arg-type]
    assert D1 not in cov.get("SZ000001", set())
    assert cov["SH600000"] == {D1, D2}


def test_plan_only_asks_for_the_gap(store: PartitionStore) -> None:
    """已覆盖的行不再请求：这是"不重复拉相同数据"的可执行定义。"""
    plan = build_plan(
        store, universe=UNIVERSE, calendar=CAL, start=D1, end=D2, registry=Registry()
    )
    # 需求 3 票 × 2 天 = 6 行；iFinD 已有 3 行 → 价格类缺 3 行
    assert plan.trading_days == 2
    by_source = {g.source: g for g in plan.gaps}
    assert by_source["ifind"].rows_missing == 3
    assert by_source["ifind"].calls == 1  # 3 行 ≪ 100 行/次
    # baostock 只负责它独有的两列，缺的是 iFinD 已覆盖但 baostock 没有的那 3 行
    assert by_source["baostock"].fields == ("tradestatus", "is_st")
    assert plan.already_covered_rows > 0
    assert plan.executable


def test_missing_calendar_means_no_conclusion(store: PartitionStore) -> None:
    """没有日历就没有需求集合；此时"零缺口"是假结论，必须显式暴露。"""
    assert required_rows(UNIVERSE, []) == {}
    plan = build_plan(store, universe=UNIVERSE, calendar=[], start=D1, end=D2)
    assert plan.gaps == []
    assert plan.total_calls == 0
    assert plan.trading_days == 0


def test_plan_falls_back_to_free_source_when_trusted_quota_cannot_cover(
    store: PartitionStore,
) -> None:
    """iFinD 的 5 次/月装不下全市场批量缺口时，价格列整体退给 baostock，而不是把计划钉死。

    这是「可信源优先」与「不浪费额度」的接缝：如果按字段首选硬指派，一次常规周缺口
    就会被判 blocked，覆盖度引擎对最常见的场景反而不可用。
    """
    days = [date(2026, 1, 1 + d) for d in range(28)]
    sh = [f"SH60{d:04d}" for d in range(300)]
    plan = build_plan(
        store, universe=sh, calendar=days, start=days[0], end=days[-1], registry=Registry()
    )
    assert plan.blocked == []
    assert plan.executable
    by_source = {g.source: g for g in plan.gaps}
    assert "ifind" not in by_source, "装不下的源不该出现在缺口里"
    assert by_source["baostock"].rows_missing == 300 * 28
    # baostock 一次只带 1 只票：请求数按票数计，不是按行数
    assert by_source["baostock"].calls == 300
    assert all(a.source == "baostock" for a in plan.assignments)


def test_plan_keeps_trusted_source_when_its_quota_fits(store: PartitionStore) -> None:
    """额度装得下时仍归可信源：退路只在额度不够时启用，不是默认走 baostock。"""
    plan = build_plan(
        store, universe=UNIVERSE, calendar=CAL, start=D1, end=D2, registry=Registry()
    )
    assert {g.source for g in plan.gaps} == {"ifind", "baostock"}
    assert plan.gaps[0].source == "ifind" or plan.gaps[1].source == "ifind"


def test_wide_backfill_is_blocked_before_any_request(store: PartitionStore) -> None:
    """iFinD 5 次/月 + 100 行/次 = 每月 500 行天花板，超了就拦，不发请求。"""
    days = [date(2026, 1, 1 + d) for d in range(1, 29)]  # 28 个"交易日"
    bj = [f"BJ92{d:04d}" for d in range(270)]
    plan = build_plan(
        store,
        universe=bj,
        calendar=days,
        start=days[0],
        end=days[-1],
        registry=Registry(sources={"ifind": IFIND}),
    )
    assert plan.total_calls > 5
    assert any("月度额度 5 次" in b for b in plan.blocked)
    assert plan.executable is False


def test_rows_per_call_respects_the_measured_cap() -> None:
    assert IFIND.rows_per_call(9) == 100
    custom = Bundle("x", "daily", ("close",), "ds")
    tight = SourceCapability(
        name="tight", bundles=(custom,), exchanges=frozenset({"SH"}), tier=1,
        max_rows_per_call=100,
    )
    assert tight.rows_per_call(9) == 100
