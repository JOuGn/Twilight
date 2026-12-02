"""增量更新的合并语义测试：不联网，用可控窗口假源。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from twilight.data.backfill import RAW_DATASET
from twilight.data.store import PART_FILE_NAME, PartitionStore
from twilight.data.update import BarsUpdater

CALENDAR = [date(2026, 9, 28), date(2026, 9, 29), date(2026, 9, 30), date(2026, 10, 8)]
BASE = {
    "SH600000": {date(2026, 9, 28): 10.0, date(2026, 9, 29): 11.0, date(2026, 9, 30): 12.0,
                 date(2026, 10, 8): 13.0},
    "SZ000001": {date(2026, 9, 28): 20.0, date(2026, 9, 29): 21.0, date(2026, 9, 30): 22.0,
                 date(2026, 10, 8): 23.0},
}


def _frame(symbol: str, rows: list[tuple[date, float]]) -> pl.DataFrame:
    n = len(rows)
    return pl.DataFrame(
        {
            "symbol": [symbol] * n,
            "date": [d for d, _ in rows],
            "open": [c for _, c in rows],
            "high": [c for _, c in rows],
            "low": [c for _, c in rows],
            "close": [c for _, c in rows],
            "preclose": [c for _, c in rows],
            "volume": [1000.0] * n,
            "amount": [10000.0] * n,
            "turn": [0.1] * n,
            "tradestatus": [1] * n,
            "pct_chg": [0.01] * n,
            "is_st": [0] * n,
        }
    )


class WindowSource:
    """按窗口返回行；revised 用来模拟源端对已发布交易日的修订。"""

    name = "fake-window"

    def __init__(
        self,
        *,
        table: dict | None = None,
        calendar: list[date] | None = None,
        fail: tuple[str, ...] = (),
        revised: dict[tuple[str, date], float] | None = None,
    ) -> None:
        self.table = table or BASE
        self.calendar = calendar if calendar is not None else CALENDAR
        self.fail = set(fail)
        self.revised = revised or {}
        self.calls: list[tuple[str, date, date]] = []

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        self.calls.append((symbol, start, end))
        if symbol in self.fail:
            raise RuntimeError(f"接口错误 {symbol}")
        rows = sorted(
            (d, self.revised.get((symbol, d), c))
            for d, c in self.table.get(symbol, {}).items()
            if start <= d <= end
        )
        return _frame(symbol, rows)

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        return [d for d in self.calendar if start <= d <= end]

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        return pl.DataFrame({"symbol": sorted(self.table)})


@pytest.fixture
def store(tmp_path: Path) -> PartitionStore:
    return PartitionStore(tmp_path / "market")


def _seed(store: PartitionStore) -> pl.DataFrame:
    """预置 dt=2026：9 月三个交易日 + 一条窗口外的 1 月历史。"""
    rows = []
    stored_days = date(2026, 10, 1)
    for symbol, table in BASE.items():
        rows.append(_frame(symbol, sorted((d, c) for d, c in table.items() if d < stored_days)))
    rows.append(_frame("SH600000", [(date(2026, 1, 5), 8.0)]))
    seeded = pl.concat(rows)
    store.write_partition(RAW_DATASET, "2026", seeded, source="seed")
    return seeded


def _read(store: PartitionStore, year: str) -> pl.DataFrame:
    return pl.read_parquet(store.partition_dir(RAW_DATASET, year) / PART_FILE_NAME)


def test_skips_when_window_has_no_trading_day(store: PartitionStore) -> None:
    job = BarsUpdater(store, WindowSource(calendar=[]))
    report = job.run(["SH600000"], date(2026, 10, 17))
    assert report.skipped_reason
    assert report.rows_by_year == {}
    assert report.target_dates == []


def test_skips_holiday_when_no_new_trading_day_beyond_stored(store: PartitionStore) -> None:
    """已入库至 09-30，10-05 是假期：整池重跑一遍已存日期是纯浪费，必须跳过。"""
    seeded = _seed(store)
    job = BarsUpdater(store, WindowSource())
    report = job.run(["SH600000", "SZ000001"], date(2026, 10, 5))

    assert "无新交易日" in (report.skipped_reason or "")
    assert job.source.calls == []  # type: ignore[attr-defined]
    assert _read(store, "2026").height == seeded.height


def test_new_trading_day_lands_and_out_of_window_history_survives(store: PartitionStore) -> None:
    _seed(store)
    job = BarsUpdater(store, WindowSource())
    report = job.run(["SH600000", "SZ000001"], date(2026, 10, 8))

    assert report.rows_by_year == {"2026": 9}
    assert report.added_rows == 8
    merged = _read(store, "2026")
    dates = sorted(merged["date"].unique().to_list())
    assert date(2026, 1, 5) in dates  # 窗口外的历史没被整分区重写抹掉
    assert date(2026, 10, 8) in dates  # 新交易日补上了
    assert merged.height == merged.select(["symbol", "date"]).unique().height


def test_source_revision_on_stored_day_wins(store: PartitionStore) -> None:
    _seed(store)
    job = BarsUpdater(store, WindowSource(revised={("SH600000", date(2026, 9, 30)): 99.0}))
    job.run(["SH600000", "SZ000001"], date(2026, 10, 8))

    merged = _read(store, "2026")
    row = merged.filter((pl.col("symbol") == "SH600000") & (pl.col("date") == date(2026, 9, 30)))
    assert row.height == 1
    assert row["close"][0] == 99.0


def test_rerun_same_day_is_skipped_by_design(store: PartitionStore) -> None:
    """同日复跑会被"无新交易日"门禁跳过，不去重也不重写分区。

    要强制回补最新已入库日，把目标日设到下一个交易日即可（见 replay 测试）。
    """
    _seed(store)
    symbols = ["SH600000", "SZ000001"]
    BarsUpdater(store, WindowSource()).run(symbols, date(2026, 10, 8))
    first = _read(store, "2026")

    second = BarsUpdater(store, WindowSource()).run(symbols, date(2026, 10, 8))
    assert "无新交易日" in (second.skipped_reason or "")
    assert _read(store, "2026").height == first.height


def test_replaying_window_overwrites_without_duplicating(store: PartitionStore) -> None:
    """跨到下一个交易日时必须重发窗口内的旧日期，且同键行被覆盖而不是堆成重复。"""
    _seed(store)
    symbols = ["SH600000", "SZ000001"]
    job = BarsUpdater(
        store,
        WindowSource(
            calendar=[*CALENDAR, date(2026, 10, 9)],
            revised={("SH600000", date(2026, 9, 30)): 42.0},
            table={
                sym: {**BASE[sym], date(2026, 10, 9): (14.0 if sym == "SH600000" else 24.0)}
                for sym in BASE
            },
        ),
    )
    report = job.run(symbols, date(2026, 10, 9), lookback_days=10)
    merged = _read(store, "2026")

    assert report.target_dates[-1] == date(2026, 10, 9)
    assert merged.height == merged.select(["symbol", "date"]).unique().height
    # 窗口内 09-28/29/30 + 10-08/09 共 5 天 × 2 票，加窗口外的 SH600000 1 行
    assert merged.height == 11
    got = merged.filter((pl.col("symbol") == "SH600000") & (pl.col("date") == date(2026, 9, 30)))
    assert got.height == 1 and got["close"][0] == 42.0  # 修订值覆盖旧值，不是多出一行


def test_window_starts_from_latest_stored_date(store: PartitionStore) -> None:
    _seed(store)
    source = WindowSource()
    job = BarsUpdater(store, source)
    job.run(["SH600000"], date(2026, 10, 8))

    # 已入库 09-30，lookback=10 → 下界取 min(09-30, 09-28)，回补近几天而非整月
    assert source.calls[0][1] == date(2026, 9, 28)
    assert source.calls[0][2] == date(2026, 10, 8)


def test_one_symbol_failure_keeps_its_old_rows_and_others_merge(store: PartitionStore) -> None:
    _seed(store)
    job = BarsUpdater(store, WindowSource(fail=("SZ000001",)))
    report = job.run(["SH600000", "SZ000001"], date(2026, 10, 8))

    assert report.aborted is False
    assert list(report.failed) == ["SZ000001"]
    merged = _read(store, "2026")
    assert merged.filter(pl.col("symbol") == "SH600000")["date"].max() == date(2026, 10, 8)
    stale = merged.filter((pl.col("symbol") == "SZ000001") & (pl.col("date") == date(2026, 9, 30)))
    assert stale.height == 1  # 失败票保留旧行，不出现半新半旧的错价


def test_aborts_on_consecutive_failures_without_touching_partition(
    store: PartitionStore,
) -> None:
    seeded = _seed(store)
    job = BarsUpdater(
        store,
        WindowSource(fail=("SH600000", "SZ000001")),
        max_consecutive_failures=2,
    )
    report = job.run(["SH600000", "SZ000001"], date(2026, 10, 8))

    assert report.aborted is True
    assert report.rows_by_year == {}
    assert _read(store, "2026").height == seeded.height


def test_first_day_of_new_year_creates_partition(store: PartitionStore) -> None:
    seeded = _seed(store)
    table = {"SH600000": {date(2027, 1, 4): 15.0}, "SZ000001": {date(2027, 1, 4): 25.0}}
    job = BarsUpdater(
        store, WindowSource(table=table, calendar=[date(2027, 1, 4)])
    )
    report = job.run(["SH600000", "SZ000001"], date(2027, 1, 4))

    assert report.target_dates == [date(2027, 1, 4)]
    assert report.rows_by_year == {"2027": 2}
    assert _read(store, "2027").height == 2
    assert _read(store, "2026").height == seeded.height  # 无新行的年份不动
