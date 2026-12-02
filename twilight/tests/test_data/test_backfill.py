"""回填作业的验收测试：断点续跑、失败登记、跨两年归并，全部离线用假源。"""

from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from twilight.data.backfill import (
    ARCHIVE_ROOT_NAME,
    RAW_DATASET,
    BarsBackfill,
    prune_archives,
)
from twilight.data.sources.base import BARS_COLUMNS
from twilight.data.store import PART_FILE_NAME, PartitionStore

SYMBOLS = ["SH600000", "SH600001", "SZ000001"]


def _bars(symbol: str) -> pl.DataFrame:
    """一只票两行：一行 2023 年末、一行 2024 年初，用来验证跨年归并。"""
    return pl.DataFrame(
        {
            "symbol": [symbol, symbol],
            "date": [date(2023, 12, 29), date(2024, 1, 2)],
            "open": [10.0, 10.2],
            "high": [10.5, 10.8],
            "low": [9.5, 10.1],
            "close": [10.2, 10.5],
            "preclose": [10.0, 10.2],
            "volume": [1_000_000.0, 2_000_000.0],
            "amount": [10_000_000.0, 20_000_000.0],
            "turn": [0.5, 0.6],
            "tradestatus": [1, 1],
            "pct_chg": [0.02, 0.03],
            "is_st": [0, 0],
        }
    )


def _empty_bars() -> pl.DataFrame:
    """零行结果：列型与 _bars 一致，模拟停牌/无数据票。"""
    return _bars("SH600000").clear()


class FakeBarsSource:
    """按票返回预置日线。fail 里的票抛异常，empty 里的票返回零行。"""

    name = "fake-source"

    def __init__(self, *, fail: tuple[str, ...] = (), empty: tuple[str, ...] = ()) -> None:
        self.fail = set(fail)
        self.empty = set(empty)
        self.calls: list[str] = []

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        self.calls.append(symbol)
        if symbol in self.fail:
            raise RuntimeError(f"接口错误 {symbol}")
        df = _empty_bars() if symbol in self.empty else _bars(symbol)
        return df.filter(pl.col("date").is_between(start, end))

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        return [date(2023, 12, 29), date(2024, 1, 2)]

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        return pl.DataFrame({"symbol": SYMBOLS})


@pytest.fixture
def store(tmp_path: Path) -> PartitionStore:
    return PartitionStore(tmp_path / "market")


@pytest.fixture
def backfill(store: PartitionStore) -> BarsBackfill:
    return BarsBackfill(store, FakeBarsSource())


@pytest.fixture
def distinct_stamps(monkeypatch: pytest.MonkeyPatch) -> None:
    """给同一秒内跑两次的归并测试发不同的归档戳。

    归档目录名 `utc_now_stamp()` 只精确到秒，两次 consolidate 落在同一秒会撞
    FileExistsError（既有实现，见 ARCHIVE_NAME_RE 的删除守卫，未在本次改动）。
    """
    seq = iter([f"2026-11-04T0{k}:00:00+00:00" for k in range(1, 9)])
    monkeypatch.setattr("twilight.data.backfill.utc_now_stamp", lambda: next(seq))


# ─── 暂存与水位线 ───────────────────────────────────────────────────────────


def test_run_stages_batches_and_advances_waterline(backfill: BarsBackfill) -> None:
    fake = backfill.source
    assert backfill.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30), batch_size=2) == 3

    batches = sorted(p.name for p in backfill.staging_dir.glob("batch_*.parquet"))
    assert batches == ["batch_00001.parquet", "batch_00002.parquet"]
    assert backfill.state.last_batch == 2
    assert sorted(backfill.state.done) == SYMBOLS
    assert fake.calls == SYMBOLS  # type: ignore[attr-defined]


def test_rerun_skips_finished_symbols(backfill: BarsBackfill) -> None:
    backfill.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30), batch_size=2)
    fake = backfill.source
    fake.calls.clear()  # type: ignore[attr-defined]

    resumed = BarsBackfill(backfill.store, fake)
    assert resumed.pending(SYMBOLS) == []
    assert resumed.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30)) == 0
    assert fake.calls == []  # type: ignore[attr-defined]
    assert resumed.state.last_batch == 2  # 空跑不产生批次号


def test_failed_symbol_is_registered_and_retried(store: PartitionStore) -> None:
    failing = FakeBarsSource(fail=("SH600001",))
    job = BarsBackfill(store, failing)
    fetched = job.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30), batch_size=10)

    assert fetched == 2
    assert job.state.done == ["SH600000", "SZ000001"]
    assert job.state.failed == {"SH600001": "RuntimeError: 接口错误 SH600001"}

    healthy = FakeBarsSource()
    retry = BarsBackfill(store, healthy)
    assert retry.pending(SYMBOLS) == ["SH600001"]
    assert retry.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30)) == 1
    assert healthy.calls == ["SH600001"]
    assert retry.state.failed == {}


def test_zero_row_symbol_is_done_without_a_batch_file(store: PartitionStore) -> None:
    job = BarsBackfill(store, FakeBarsSource(empty=("SH600001",)))
    assert job.run(["SH600001"], date(2000, 1, 1), date(2026, 9, 30)) == 1
    assert job.state.done == ["SH600001"]
    assert job.state.last_batch == 0
    assert list(job.staging_dir.glob("batch_*.parquet")) == []


# ─── 按年归并 ───────────────────────────────────────────────────────────────


def test_consolidate_splits_year_partitions(backfill: BarsBackfill) -> None:
    backfill.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30), batch_size=2)

    written = backfill.consolidate()
    assert written == {"2023": 3, "2024": 3}

    market = backfill.store.market_root
    assert (market / RAW_DATASET / "dt=2023" / PART_FILE_NAME).exists()
    assert (market / RAW_DATASET / "dt=2024" / PART_FILE_NAME).exists()

    scanned = backfill.store.scan(RAW_DATASET).collect()
    assert scanned.height == 6
    assert [c for c in scanned.columns if c != "dt"] == BARS_COLUMNS
    assert set(scanned["dt"].to_list()) == {"2023", "2024"}
    assert scanned["symbol"].n_unique() == 3
    assert backfill.store.verify(RAW_DATASET) == []


def test_consolidate_registers_source_name_in_manifest(backfill: BarsBackfill) -> None:
    backfill.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    backfill.consolidate()
    records = backfill.store.manifest.records(RAW_DATASET)
    assert {r.source for r in records} == {"fake-source"}


def test_consolidate_archives_batches_instead_of_deleting(backfill: BarsBackfill) -> None:
    backfill.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    backfill.consolidate()

    staging = backfill.staging_dir
    assert not staging.exists()
    archived = sorted((staging.parent / "archive").rglob("batch_*.parquet"))
    assert len(archived) == 1  # 批次文件是被搬走的，不是被删掉的


def test_consolidate_without_batches_raises(backfill: BarsBackfill) -> None:
    with pytest.raises(FileNotFoundError, match="暂存区没有批次文件"):
        backfill.consolidate()


def test_consolidate_rejects_empty_batches(backfill: BarsBackfill) -> None:
    backfill.staging_dir.mkdir(parents=True, exist_ok=True)
    _empty_bars().write_parquet(backfill.staging_dir / "batch_00001.parquet")
    with pytest.raises(ValueError, match="没有数据行"):
        backfill.consolidate()


# ─── 归档保留策略 ───────────────────────────────────────────────────────────


def _make_archive(archive_root: Path, name: str, *, age_days: float = 0.0) -> Path:
    path = archive_root / name
    path.mkdir(parents=True)
    (path / "batch_00001.parquet").write_bytes(b"PAR1")
    if age_days:
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
    return path


def test_prune_keeps_only_the_newest_archive(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    older = _make_archive(root, "2026-09-01T0000000000")
    newest = _make_archive(root, "2026-09-05T0000000000")

    assert prune_archives(root) == ["2026-09-01T0000000000"]
    assert newest.exists() and not older.exists()


def test_prune_drops_archives_beyond_retention_window(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    stale = _make_archive(root, "2026-01-01T0000000000", age_days=45)
    fresh = _make_archive(root, "2026-09-05T0000000000", age_days=10)

    assert prune_archives(root) == ["2026-01-01T0000000000"]
    assert not stale.exists() and fresh.exists()


def test_prune_matches_real_archive_stamp_names(tmp_path: Path) -> None:
    """归档名形状一变，保留策略就静默失效——这条锁住真实 stamp 与正则一致。"""
    from twilight.data.backfill import ARCHIVE_NAME_RE
    from twilight.data.manifest import utc_now_stamp

    name = utc_now_stamp().replace(":", "").replace("+", "")
    root = tmp_path / "archive"
    assert ARCHIVE_NAME_RE.match(name), name
    stale = _make_archive(root, "2020-01-01T0000000000", age_days=60)
    fresh = _make_archive(root, name)

    assert prune_archives(root) == ["2020-01-01T0000000000"]
    assert fresh.exists() and not stale.exists()


def test_prune_ignores_names_that_are_not_archives(tmp_path: Path) -> None:
    """归档目录名有固定形状；不符合的目录哪怕更旧也不碰。"""
    root = tmp_path / "archive"
    stray = _make_archive(root, "keep-me", age_days=90)

    assert prune_archives(root) == []
    assert stray.exists()


def test_prune_on_missing_root_is_noop(tmp_path: Path) -> None:
    assert prune_archives(tmp_path / "archive") == []


def test_prune_with_keep_zero_clears_every_archive(tmp_path: Path) -> None:
    """分区已通过对账时，用 keep=0 一次性清空归档。"""
    root = tmp_path / "archive"
    names = ["2026-09-01T0000000000", "2026-09-05T0000000000"]
    for name in names:
        _make_archive(root, name)

    assert prune_archives(root, keep=0) == names
    assert [p.name for p in root.iterdir()] == []


def test_consolidate_prunes_previous_archives(backfill: BarsBackfill) -> None:
    archive_root = backfill.staging_dir.parent / ARCHIVE_ROOT_NAME
    stale = _make_archive(archive_root, "2026-01-01T0000000000")

    backfill.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    backfill.consolidate()

    assert not stale.exists()
    assert [p.name for p in archive_root.iterdir()] != []
    assert len(list(archive_root.iterdir())) == 1


# ─── 中断安全 ───────────────────────────────────────────────────────────────


def test_run_breaks_out_after_consecutive_failures(store: PartitionStore) -> None:
    """会话整体失效时，逐票重试会在同一秒内把全市场标成 failed 还 exit 0。"""
    universe = [f"SH60{i:04d}" for i in range(10)]
    job = BarsBackfill(store, FakeBarsSource(fail=tuple(universe)), max_consecutive_failures=3)
    fake = job.source

    assert job.run(universe, date(2000, 1, 1), date(2026, 9, 30)) == 0
    assert fake.calls == universe[:3]  # type: ignore[attr-defined]
    assert "连续 3 只取数失败" in (job.abort_reason or "")
    assert sorted(job.state.failed) == universe[:3]
    assert job.state.done == []
    # 失败票不进 done，所以 10 只全都还是待办：熔断不消耗任何票的重试机会
    assert job.pending(universe) == universe


def test_consecutive_counter_resets_on_success(store: PartitionStore) -> None:
    universe = [f"SH60{i:04d}" for i in range(6)]
    failing = tuple(code for i, code in enumerate(universe) if i % 2)
    job = BarsBackfill(store, FakeBarsSource(fail=failing), max_consecutive_failures=2)

    assert job.run(universe, date(2000, 1, 1), date(2026, 9, 30)) == 3
    assert job.abort_reason is None
    assert sorted(job.state.done) == universe[::2]


def test_aborted_run_flushes_what_was_already_fetched(store: PartitionStore) -> None:
    universe = ["SH600000", "SH600001", "SH600002", "SH600003", "SH600004"]
    job = BarsBackfill(
        store,
        FakeBarsSource(fail=("SH600002", "SH600003", "SH600004")),
        max_consecutive_failures=3,
    )

    assert job.run(universe, date(2000, 1, 1), date(2026, 9, 30)) == 2
    batches = list(job.staging_dir.glob("batch_*.parquet"))
    assert len(batches) == 1
    assert pl.read_parquet(batches[0]).height == 4  # 2 只 × 2 行，已落盘不重取


def test_failed_flush_leaves_no_tmp_and_no_waterline_change(
    backfill: BarsBackfill, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: pl.DataFrame, *args: object, **kwargs: object) -> None:
        raise OSError("磁盘写入失败")

    monkeypatch.setattr(pl.DataFrame, "write_parquet", boom)
    with pytest.raises(OSError, match="磁盘写入失败"):
        backfill.run(SYMBOLS[:1], date(2000, 1, 1), date(2026, 9, 30))

    leftovers = list(backfill.staging_dir.glob("*.tmp"))
    assert leftovers == []
    assert backfill.state.last_batch == 0


# ─── 整分区覆盖的丢数防护 ─────────────────────────────────────────────────────


def _seeded_full(store: PartitionStore) -> None:
    """先做一次全池 backfill + 归并，造出"分区里已有 3 只票"的前置状态。"""
    job = BarsBackfill(store, FakeBarsSource())
    job.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    job.consolidate()


def test_consolidate_refuses_to_shrink_an_existing_partition(store: PartitionStore) -> None:
    """窄范围回填撞上已有分区时必须停手。

    2026-11-04 接 iFinD 时发现的真实脚坑：给一部分票跑 backfill --source ifind 再 finalize，
    整分区重写会把分区里其余票的历史行抹掉，而作业以成功结束。日常补数本该走 data update。
    """
    _seeded_full(store)
    before = store.scan(RAW_DATASET).collect().height
    assert before == 6

    partial = BarsBackfill(PartitionStore(store.market_root), FakeBarsSource())
    partial.run(["SH600002"], date(2000, 1, 1), date(2026, 9, 30))
    with pytest.raises(RuntimeError, match="data update") as exc:
        partial.consolidate()
    assert "丢 3 行" in str(exc.value)
    # 报错必须发生在写分区之前：既有分区一个字节都不能动
    assert store.scan(RAW_DATASET).collect().height == before
    assert store.verify() == []
    # 暂存区也保持原样（批次号沿用 state 里的水位线，不保证是 1），确认后可以重来
    assert list(partial.staging_dir.glob("batch_*.parquet")), "被拒后暂存批次不能归档"


def test_overwrite_existing_is_the_explicit_escape_hatch(
    store: PartitionStore, distinct_stamps: None
) -> None:
    _seeded_full(store)
    partial = BarsBackfill(PartitionStore(store.market_root), FakeBarsSource())
    partial.run(["SH600002"], date(2000, 1, 1), date(2026, 9, 30))
    written = partial.consolidate(overwrite_existing=True)

    assert written == {"2023": 1, "2024": 1}
    after = store.scan(RAW_DATASET).collect()
    assert after["symbol"].unique().to_list() == ["SH600002"]


def test_consolidate_allows_rebuild_when_batch_covers_everything(
    store: PartitionStore, distinct_stamps: None
) -> None:
    """完整覆盖既有键时不该拦：判据是键集差，不是"分区存在就拒绝"。"""
    _seeded_full(store)
    again = BarsBackfill(PartitionStore(store.market_root), FakeBarsSource())
    again.state.done = []
    again.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    assert again.consolidate() == {"2023": 3, "2024": 3}


class RepairSource(FakeBarsSource):
    """重拉已有票：同键改值 + 多给一天，用来同时证明"覆盖"与"新增"。"""

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        base = _bars(symbol)
        extra = base.slice(1, 1).with_columns(
            pl.lit(date(2024, 1, 3)).alias("date"),
            pl.lit(10.6).alias("close"),  # 必须落在 low/high 之间，否则质量门禁会挡
        )
        rows = pl.concat([base, extra]).with_columns(
            pl.when(pl.col("date") == date(2024, 1, 2))
            .then(pl.lit(10.7))
            .otherwise(pl.col("close"))
            .alias("close")
        )
        return rows.filter(pl.col("date").is_between(start, end))


def test_consolidate_merge_existing_adds_rows_without_losing_other_symbols(
    store: PartitionStore, distinct_stamps: None
) -> None:
    """补单票历史缺口走 merge：其它票一行不少，同键以新批为准，新键被加入。"""
    _seeded_full(store)
    repair = BarsBackfill(PartitionStore(store.market_root), RepairSource())
    assert repair.run(["SH600000"], date(2000, 1, 1), date(2026, 9, 30), force=True) == 1
    written = repair.consolidate(merge_existing=True)

    after = store.scan(RAW_DATASET).collect()
    assert written == {"2023": 3, "2024": 4}
    assert set(after["symbol"].to_list()) == set(SYMBOLS)
    assert after.height == 7  # 6 行旧数据 + 1 行新日期
    repaired = after.filter(pl.col("symbol") == "SH600000").sort("date")
    assert repaired["date"].to_list() == [
        date(2023, 12, 29),
        date(2024, 1, 2),
        date(2024, 1, 3),
    ]
    assert repaired["close"].to_list() == [10.2, 10.7, 10.6]
    assert store.verify() == []


def test_force_refetches_symbols_already_marked_done(store: PartitionStore) -> None:
    """done 只记"拉过"不记区间，修中段缺口必须能绕过它。"""
    job = BarsBackfill(store, FakeBarsSource())
    job.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    again = FakeBarsSource()
    resumed = BarsBackfill(store, again)
    assert resumed.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30)) == 0
    assert again.calls == []
    assert resumed.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30), force=True) == 3
    assert again.calls == SYMBOLS


def test_overwrite_and_merge_are_mutually_exclusive(store: PartitionStore) -> None:
    job = BarsBackfill(store, FakeBarsSource())
    job.run(SYMBOLS, date(2000, 1, 1), date(2026, 9, 30))
    with pytest.raises(ValueError, match="互斥"):
        job.consolidate(overwrite_existing=True, merge_existing=True)
