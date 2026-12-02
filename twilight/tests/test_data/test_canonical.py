"""日线归并层测试：优先级规则、行级溯源、代码映射、两源偏差统计。

不联网，直接往 PartitionStore 写两份 raw 再归并，验证的是"规则本身"而不是源端。
"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from twilight.data.backfill import RAW_DATASET
from twilight.data.canonical import (
    CANONICAL_DATASET,
    IFIND_RAW_DATASET,
    DailyCanonicalizer,
    apply_aliases,
    load_aliases,
)
from twilight.data.sources.base import BARS_COLUMNS
from twilight.data.store import PartitionStore

D1 = date(2026, 9, 29)
D2 = date(2026, 9, 30)


def bars(rows: list[dict[str, object]]) -> pl.DataFrame:
    """按 raw 的真实 dtype 造行：tradestatus/is_st 必须是 Int64，否则两源拼不上。"""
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


def baostock_frame() -> pl.DataFrame:
    return bars(
        [
            # 沪深：两源都有，baostock 的量额是精确值
            {"symbol": "SH600519", "date": D1, "close": 1235.58, "volume": 2636630.0,
             "tradestatus": 1, "is_st": 0},
            {"symbol": "SH600519", "date": D2, "close": 1258.62, "volume": 3833098.0,
             "tradestatus": 1, "is_st": 0},
            # 只有 baostock 有（iFinD 那天没抓到）
            {"symbol": "SZ000001", "date": D1, "close": 11.35, "volume": 69097909.0,
             "tradestatus": 1, "is_st": 0},
        ]
    )


def ifind_frame() -> pl.DataFrame:
    return bars(
        [
            # 实测 iFinD 显示值：1.0454 亿 而不是 104535745
            {"symbol": "SH600519", "date": D1, "close": 1235.58, "volume": 2636600.0},
            {"symbol": "SH600519", "date": D2, "close": 1258.62, "volume": 3833100.0},
            {"symbol": "SZ000001", "date": D2, "close": 11.57, "volume": 104540000.0},
            # 北交所：baostock 结构性 0 行，只有 iFinD 能补
            {"symbol": "BJ920799", "date": D2, "close": 27.43, "volume": 120000.0},
        ]
    )


@pytest.fixture
def store(tmp_path) -> PartitionStore:
    s = PartitionStore(tmp_path / "market")
    s.write_partition(RAW_DATASET, "2026", baostock_frame(), source="baostock")
    s.write_partition(IFIND_RAW_DATASET, "2026", ifind_frame(), source="ifind")
    return s


def test_field_merge_prefers_trusted_source_but_keeps_baostock_flags(
    store: PartitionStore,
) -> None:
    """口径反转的关键补偿：价格量额认 iFinD，但 baostock 独有的两列仍然被取用。

    这条断言之所以重要，是因为"Wind/iFinD 默认可靠"如果配上整行择一源，SH 行就没有
    tradestatus 和 is_st 了，下游 ST 过滤与停牌判定会静默拿到全 null。字段级补齐让
    同一行可以是混源的，并把贡献源列表写进 _sources。
    """
    job = DailyCanonicalizer(store)
    chosen = job.combine(job.load_frames()[0])

    assert chosen.columns[-1] == "_sources"
    row = chosen.filter((pl.col("symbol") == "SH600519") & (pl.col("date") == D2)).to_dicts()[0]
    assert row["_source"] == "ifind", "行内的最高优先贡献源"
    assert row["_sources"] == "ifind+baostock", "贡献源列表按优先级顺序，可审计"
    assert row["volume"] == pytest.approx(3_833_100.0), "量额取 iFinD（四舍五入显示值）"
    assert row["tradestatus"] == 1, "停牌标记只有 baostock 有，字段级补齐必须把它保住"
    assert row["is_st"] == 0

    # 北交所：baostock 没有这页，两列只能是 null，不能拿别的源的值瞎填
    bj = chosen.filter(pl.col("symbol") == "BJ920799").to_dicts()[0]
    assert bj["_sources"] == "ifind"
    assert bj["tradestatus"] is None

    # baostock 独有的日期仍然要在（iFinD 没这行），这是"补缺"而不是"替换"
    assert chosen.filter(pl.col("symbol") == "SZ000001").sort("date")["_source"].to_list() == [
        "baostock",
        "ifind",
    ]


def test_row_mode_keeps_a_single_source_per_row(store: PartitionStore) -> None:
    """merge_mode="row" 保留旧行为：整行只来自一个源，代价是丢掉另一源的独有列。"""
    job = DailyCanonicalizer(store, merge_mode="row")
    chosen = job.combine(job.load_frames()[0])
    sh = chosen.filter((pl.col("symbol") == "SH600519") & (pl.col("date") == D2)).to_dicts()[0]
    assert sh["_sources"] == "ifind", "行级模式不会跨源拼列"
    assert sh["tradestatus"] is None
    assert chosen.height == 5


def test_run_writes_partitions_that_scan_and_verify(store: PartitionStore) -> None:
    job = DailyCanonicalizer(store)
    report = job.run()

    assert report.rows_by_partition == {"2026": 5}
    assert report.overlap_rows == 2
    assert report.ifind_only_rows == 2  # SZ000001/D2 + BJ920799
    assert report.baostock_only_rows == 1  # SZ000001/D1
    df = store.scan(CANONICAL_DATASET).collect()
    assert df.height == 5
    assert set(df.columns) == set(BARS_COLUMNS) | {"_source", "_sources", "dt"}
    assert store.verify() == []
    # 同一 (symbol,date) 不允许出现两行，否则下游按日频算会重复计数
    assert df.unique(subset=["symbol", "date"]).height == df.height


def test_dry_run_reports_without_writing(store: PartitionStore) -> None:
    report = DailyCanonicalizer(store).run(write=False)
    assert report.rows_by_partition == {"2026": 5}
    with pytest.raises(FileNotFoundError):
        store.scan(CANONICAL_DATASET)


def test_missing_ifind_raw_degrades_to_single_source(store: PartitionStore) -> None:
    job = DailyCanonicalizer(store, sources={"baostock": RAW_DATASET, "ifind": "no_such_ds"})
    report = job.run()
    assert report.rows_by_partition == {"2026": 3}
    assert report.ifind_only_rows == 0


def test_year_filter_is_pushed_down_to_partition_scan(store: PartitionStore) -> None:
    """年份必须下推做分区裁剪，且区间外无分区要报"空结果"而不是抛异常。"""
    assert DailyCanonicalizer(store).run(start_year=2026, end_year=2026).rows_by_partition == {
        "2026": 5
    }
    report = DailyCanonicalizer(store).run(start_year=2027)
    assert report.rows_by_partition == {}
    assert report.skipped_reason is not None
    assert "区间 2027" in report.skipped_reason, "空结果必须回显区间，否则调度日志读不出原因"


def test_unconfigured_exchange_rows_are_dropped(store: PartitionStore) -> None:
    """只配 SH 优先级时，SZ/BJ 的行必须被显式丢弃（并告警），不能默认收进来。"""
    job = DailyCanonicalizer(store, priority={"SH": ["baostock", "ifind"]})
    chosen = job.combine(job.load_frames()[0])
    assert chosen["symbol"].unique().to_list() == ["SH600519"]
    assert chosen.height == 2


def test_alias_remaps_ifind_codes_and_reports_collisions() -> None:
    """北交所代码切换：实测 iFinD 把 830799.BJ 返回成 920799.BJ。

    档案若沿用旧代码，必须靠显式 alias 表映射，不能靠名称模糊匹配。
    """
    frame = ifind_frame()
    out, moved, clash = apply_aliases(frame, {"BJ920799": "BJ830799"})
    assert moved == 1
    assert "BJ830799" in out["symbol"].to_list()
    assert "BJ920799" not in out["symbol"].to_list()
    assert clash == []

    # 两只票被映射到同一主键 = alias 表写错，必须暴露而不是静默去重
    dupes = pl.concat([frame, frame.with_columns(pl.lit("BJ920047").alias("symbol"))])
    _out, _moved, clash = apply_aliases(dupes, {"BJ920047": "BJ920799"})
    assert clash == ["BJ920799"]


def test_load_aliases_reads_yaml_and_ignores_missing(tmp_path) -> None:
    assert load_aliases(None) == {}
    assert load_aliases(tmp_path / "nope.yaml") == {}
    path = tmp_path / "alias.yaml"
    path.write_text("BJ920799: BJ830799\n", encoding="utf-8")
    assert load_aliases(path) == {"BJ920799": "BJ830799"}


def test_alias_flows_through_run_into_report(store: PartitionStore) -> None:
    report = DailyCanonicalizer(store).run(aliases={"BJ920799": "BJ830799"}, write=False)
    assert report.remapped == 1


def test_reconcile_quantifies_the_rounding_gap(store: PartitionStore) -> None:
    """两源偏差统计：价应完全一致，量额差在 1e-5 相对量级 —— 这正是优先级规则的依据。"""
    table = DailyCanonicalizer(store).reconcile()
    by_field = {str(r["field"]): r for r in table.iter_rows(named=True)}

    assert by_field["close"]["comparable_rows"] == 2
    assert by_field["close"]["mismatch_rows"] == 0
    assert by_field["volume"]["mismatch_rows"] == 2
    assert 0 < by_field["volume"]["max_rel_diff"] < 1e-4
