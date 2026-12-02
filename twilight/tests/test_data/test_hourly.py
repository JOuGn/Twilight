"""日内线捕获作业的合并语义测试：不联网，用可控假源。"""

from __future__ import annotations

from datetime import date, datetime

import polars as pl
import pytest

from twilight.data.hourly import HourlyCapture
from twilight.data.quality import QualityGateError
from twilight.data.store import PartitionStore

TARGET = date(2026, 11, 4)
# 实测的 60 分钟右标口径：一天 4 根
BAR_TIMES = ["10:30", "11:30", "14:00", "15:00"]


def _intraday(rows: list[tuple[str, str, float, float]]) -> pl.DataFrame:
    """rows: (symbol, hh:mm, close, volume) -> 满足 INTRADAY_COLUMNS 的表。"""
    from twilight.data.sources.ifind import INTRADAY_SCHEMA

    recs = []
    for symbol, hhmm, close, volume in rows:
        stamp = datetime.strptime(f"{TARGET} {hhmm}", "%Y-%m-%d %H:%M")
        recs.append(
            {
                "symbol": symbol,
                "date": stamp.date(),
                "datetime": stamp,
                "interval": "60m",
                "open": close,
                "high": close,
                "low": close,
                "close": close,
                "volume": volume,
                "amount": close * volume,
                "turn": 0.1,
                "pct_chg": 0.5,
            }
        )
    if not recs:
        return pl.DataFrame(schema=INTRADAY_SCHEMA)
    return pl.DataFrame(recs, schema=INTRADAY_SCHEMA)


class FakeHourlySource:
    name = "ifind"

    def __init__(
        self,
        by_batch: list[list[tuple[str, str, float, float]]] | None = None,
        *,
        batch_size: int = 2,
        fail_batches: set[int] | None = None,
        returned_date: date | None = None,
    ) -> None:
        self.by_batch = by_batch or []
        self.batch_size = batch_size
        self.fail_batches = fail_batches or set()
        self.calls: list[list[str]] = []
        self.returned_date = returned_date or TARGET

    def batches(self, symbols):
        step = self.batch_size
        return [list(symbols[i : i + step]) for i in range(0, len(symbols), step)]

    def fetch_intraday(self, symbols):
        index = len(self.calls)
        self.calls.append(list(symbols))
        if index in self.fail_batches:
            raise RuntimeError("桥接退出码 1")
        rows = self.by_batch[index] if index < len(self.by_batch) else []
        frame = _intraday(rows)
        if self.returned_date != TARGET:
            shift = (self.returned_date - TARGET).days
            frame = frame.with_columns(
                (pl.col("date") + pl.duration(days=shift)).alias("date"),
                (pl.col("datetime") + pl.duration(days=shift)).alias("datetime"),
            )
        return frame


@pytest.fixture
def store(tmp_path):
    return PartitionStore(tmp_path / "market")


def full_batch(symbols: list[str], price: float = 11.0) -> list[tuple[str, str, float, float]]:
    return [(s, t, price, 1000.0) for s in symbols for t in BAR_TIMES]


def test_capture_writes_year_partition_and_manifest(store: PartitionStore) -> None:
    symbols = ["SH600519", "SZ000001", "SH600000", "SZ000002"]
    src = FakeHourlySource([full_batch(symbols[:2]), full_batch(symbols[2:])])
    report = HourlyCapture(store, src).run(symbols, TARGET)

    assert report.ok
    assert report.rows == 16
    assert report.rows_by_partition == {"2026": 16}
    assert report.symbols_with_data == 4
    assert report.missing == []
    df = store.scan("hourly_bars_raw").collect()
    assert set(df["symbol"].to_list()) == set(symbols)
    assert df.filter(pl.col("symbol") == "SH600519")["datetime"].to_list()[0].strftime(
        "%H:%M"
    ) == "10:30"
    assert store.verify() == []


def test_recapture_overwrites_same_key_bars(store: PartitionStore) -> None:
    """盘中预取到的 provisional bar 必须被收盘后的定稿值覆盖，而不是留下两份。"""
    symbols = ["SH600519", "SZ000001"]
    first = FakeHourlySource([full_batch(symbols, price=11.0)])
    HourlyCapture(store, first).run(symbols, TARGET)

    second = FakeHourlySource([full_batch(symbols, price=12.5)])
    job = HourlyCapture(store, second)
    report = job.run(symbols, TARGET, force=True)

    assert report.rows == 8
    df = store.scan("hourly_bars_raw").collect()
    assert df.height == 8, "同 (symbol,datetime) 不能出现两份 bar"
    assert set(df["close"].to_list()) == {12.5}


def test_already_captured_is_skipped_without_force(store: PartitionStore) -> None:
    symbols = ["SH600519", "SZ000001"]
    job = HourlyCapture(store, FakeHourlySource([full_batch(symbols)]))
    job.run(symbols, TARGET)
    again = HourlyCapture(store, FakeHourlySource([full_batch(symbols)])).run(symbols, TARGET)
    assert again.skipped_reason
    assert "已捕获" in again.skipped_reason


def test_off_date_response_is_not_written(store: PartitionStore) -> None:
    """非交易日运行会拿到上一交易日的 bar —— 写进"今天"就是污染。"""
    symbols = ["SH600519", "SZ000001"]
    src = FakeHourlySource([full_batch(symbols)], returned_date=date(2026, 11, 3))
    report = HourlyCapture(store, src).run(symbols, TARGET)
    assert report.returned_date == date(2026, 11, 3)
    assert "非交易日" in (report.skipped_reason or "")
    with pytest.raises(FileNotFoundError):
        store.scan("hourly_bars_raw")


def test_no_bars_at_all_is_skipped_not_failed(store: PartitionStore) -> None:
    src = FakeHourlySource([[], []])
    report = HourlyCapture(store, src).run(["SH600519", "SZ000001"], TARGET)
    assert report.failed == {}
    assert len(report.missing) == 2
    assert report.skipped_reason


def test_missing_symbol_counts_as_no_data_not_failure(store: PartitionStore) -> None:
    """源侧只回了 SH600519：另一只当天无成交是事实，不能进 failed 清单把调度报红。"""
    symbols = ["SH600519", "SZ000001"]
    src = FakeHourlySource([full_batch(["SH600519"])])
    report = HourlyCapture(store, src, max_consecutive_failures=3).run(symbols, TARGET)
    assert report.failed == {}
    assert report.missing == ["SZ000001"]
    assert report.symbols_with_data == 1


def test_partial_bar_count_is_reported(store: PartitionStore) -> None:
    """收盘后只回 2 根（半天市/临时停牌）必须可见，否则下游按全天 4 根算就是错的。"""
    symbols = ["SH600519", "SZ000001"]
    src = FakeHourlySource(
        [[(s, t, 11.0, 1000.0) for s in symbols for t in BAR_TIMES[:2]]]
    )
    report = HourlyCapture(store, src).run(symbols, TARGET)
    assert report.partial == {"SH600519": 2, "SZ000001": 2}


def test_batch_failure_is_attributed_per_symbol(store: PartitionStore) -> None:
    symbols = ["SH600519", "SZ000001", "SH600000", "SZ000002"]
    src = FakeHourlySource(
        [full_batch(symbols[:2]), full_batch(symbols[2:])], fail_batches={1}
    )
    report = HourlyCapture(store, src, max_consecutive_failures=3).run(symbols, TARGET)
    assert not report.ok
    assert sorted(report.failed) == ["SH600000", "SZ000002"]
    assert report.missing == [], "取数失败的票不能同时算进「当日无数据」这本账"
    assert report.aborted is False
    assert report.rows_by_partition == {"2026": 8}, "首批成功的数据不能因为后批失败被丢"


def test_consecutive_batch_failures_trip_the_breaker(store: PartitionStore) -> None:
    symbols = [f"SH6000{i:02d}" for i in range(6)]
    src = FakeHourlySource(fail_batches={0, 1, 2})
    report = HourlyCapture(store, src, max_consecutive_failures=3).run(symbols, TARGET)
    assert report.aborted is True
    assert len(report.failed) == 6


def test_quality_gate_still_blocks_critical_rows(store: PartitionStore) -> None:
    """软指标（缺失率）不阻断，但 high<low 这种硬伤必须挡在落盘前。"""
    from twilight.data.sources.ifind import INTRADAY_SCHEMA

    bad = pl.DataFrame(
        [
            {
                "symbol": "SH600519",
                "date": TARGET,
                "datetime": datetime(2026, 11, 4, 10, 30),
                "interval": "60m",
                "open": 12.0,
                "high": 11.0,
                "low": 13.0,
                "close": 11.5,
                "volume": 1000.0,
                "amount": 11500.0,
                "turn": 0.1,
                "pct_chg": 0.5,
            }
        ],
        schema=INTRADAY_SCHEMA,
    )

    class BrokenSource:
        name = "ifind"

        def batches(self, symbols):
            return [list(symbols)]

        def fetch_intraday(self, _symbols):
            return bad

    with pytest.raises(QualityGateError):
        HourlyCapture(store, BrokenSource()).run(["SH600519"], TARGET)
    with pytest.raises(FileNotFoundError):
        store.scan("hourly_bars_raw")


def test_state_file_records_watermark(store: PartitionStore) -> None:
    symbols = ["SH600519", "SZ000001"]
    job = HourlyCapture(store, FakeHourlySource([full_batch(symbols)]))
    job.run(symbols, TARGET)
    assert job.state.last_captured == TARGET.isoformat()
    assert (store.market_root / "_meta" / "hourly_bars_raw_state.yaml").exists()
