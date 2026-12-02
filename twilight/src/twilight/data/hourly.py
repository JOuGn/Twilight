"""日内定周期线（默认 60 分钟）每日捕获作业。

为什么这个作业只能"当天抓、往后攒"：iFinD 的 ``stock_highfreq_quotes`` 没有日期参数，
实测传 ``startDate``/``end_date`` 会被忽略、仍然只返回当前交易日（取证见 sources/ifind.py
模块注释第 3 条）。所以这里没有 backfill 的对应物，只有一个幂等的日级捕获器：
历史小时线的唯一来源是"从今天起每个交易日抓一次"。

三条必须守住的写入纪律：

1. **只认收盘后的数**。盘中 bar 是 provisional —— 实测 11:25 取到的 11:30 bar
   close=1469.67，11:27 再取变成 1467.25。所以合并语义是"新行胜出"，重跑即覆盖；
   调度上把捕获放在收盘后（见 scripts/hourly_update.ps1）。
2. **源侧返回日期不等于目标日就不落盘**。非交易日运行时高频工具会给出上一个交易日的 bar，
   把它写进"今天"是污染；这里直接跳过并写明原因，让调度日志可见。
3. **区分"没数据"和"取数失败"**。停牌/无成交的票当天返回 0 行是事实，不是故障；
   请求本身失败才是故障。前者进 ``missing``，后者进 ``failed`` 并按连续失败熔断——
   和日线 backfill/update 一样，绝不把采集故障伪装成数据缺失。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from twilight.core.atomic import atomic_write_bytes
from twilight.core.logger import logger
from twilight.data.manifest import utc_now_stamp
from twilight.data.quality import run_quality_gate
from twilight.data.sources.base import INTRADAY_COLUMNS
from twilight.data.sources.ifind import expected_bar_times
from twilight.data.store import PART_FILE_NAME, PartitionStore

HOURLY_DATASET = "hourly_bars_raw"
JOIN_KEYS = ["symbol", "datetime"]
SORT_KEYS = ("symbol", "datetime")
MAX_CONSECUTIVE_FAILURES = 5
STATE_VERSION = 1


@dataclass
class CaptureReport:
    """一次捕获的结果，供 CLI 打印与调度日志判读。"""

    target_date: date
    requested: int = 0
    batches: int = 0
    rows: int = 0
    symbols_with_data: int = 0
    missing: list[str] = field(default_factory=list)
    partial: dict[str, int] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    rows_by_partition: dict[str, int] = field(default_factory=dict)
    returned_date: date | None = None
    skipped_reason: str | None = None
    aborted: bool = False

    @property
    def ok(self) -> bool:
        return not self.aborted and not self.failed

    def summary(self) -> str:
        if self.skipped_reason:
            return f"跳过: {self.skipped_reason}"
        return (
            f"目标日 {self.target_date} 请求 {self.requested} 只 / {self.batches} 批，"
            f"落 {self.rows} 行（{self.symbols_with_data} 只有 bar），"
            f"无数据 {len(self.missing)}，不完整 {len(self.partial)}，"
            f"失败 {len(self.failed)}，分区 {self.rows_by_partition}"
        )


class HourlyState:
    """捕获水位线与失败登记。"""

    def __init__(self, path: Path, dataset: str) -> None:
        self.path = Path(path)
        self.dataset = dataset
        self.failed: dict[str, str] = {}
        self.last_captured: str | None = None
        if self.path.exists():
            with self.path.open(encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            self.failed = dict(data.get("failed") or {})
            self.last_captured = data.get("last_captured")

    def save(self) -> None:
        payload = {
            "version": STATE_VERSION,
            "dataset": self.dataset,
            "updated_at": utc_now_stamp(),
            "last_captured": self.last_captured,
            "failed": dict(sorted(self.failed.items())),
        }
        atomic_write_bytes(
            self.path, yaml.safe_dump(payload, allow_unicode=True, sort_keys=True).encode("utf-8")
        )


class HourlyCapture:
    """把目标交易日的定周期 bar 补进 raw 分区。"""

    def __init__(
        self,
        store: PartitionStore,
        source: Any,
        *,
        dataset: str = HOURLY_DATASET,
        interval: int = 60,
        max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
    ) -> None:
        self.store = store
        self.source = source
        self.dataset = dataset
        self.interval = interval
        self.max_consecutive_failures = max_consecutive_failures
        self.state = HourlyState(
            store.market_root / "_meta" / f"{dataset}_state.yaml", dataset
        )

    def run(
        self,
        symbols: Sequence[str],
        target_date: date,
        *,
        force: bool = False,
    ) -> CaptureReport:
        report = CaptureReport(target_date=target_date, requested=len(symbols))
        if self.state.last_captured == target_date.isoformat() and not force:
            report.skipped_reason = (
                f"{target_date} 已捕获过（bar 是收盘后定稿值，重跑请显式 --force）"
            )
            logger.info(report.skipped_reason)
            return report

        # 失败登记每次重算：日内捕获有水位线（last_captured），旧失败留着只会让调度长期报红。
        # 清空只能发生在开头 —— 放在收尾会把本轮刚登记的失败一起抹掉（2026-11-04 测试抓到）。
        self.state.failed = {}
        frames: list[pl.DataFrame] = []
        requested_all = list(dict.fromkeys(str(s) for s in symbols))
        consecutive_failures = 0
        for batch in self._batches(requested_all):
            report.batches += 1
            try:
                frame = self.source.fetch_intraday(batch)
            except Exception as exc:
                for symbol in batch:
                    self.state.failed[symbol] = f"{type(exc).__name__}: {exc}"
                consecutive_failures += 1
                logger.warning(f"日内取数失败并登记 {len(batch)} 只: {exc}")
                if consecutive_failures >= self.max_consecutive_failures:
                    report.aborted = True
                    report.failed = dict(self.state.failed)
                    self.state.save()
                    logger.error(
                        f"连续 {consecutive_failures} 批失败，判定为源侧/网络故障，捕获中止"
                    )
                    return report
                continue
            for symbol in batch:
                self.state.failed.pop(symbol, None)
            consecutive_failures = 0
            if frame.height:
                frames.append(frame)

        if not frames:
            report.missing = self._no_data(requested_all)
            self.state.save()
            report.skipped_reason = "全部标的当日无 bar（非交易日或源侧无数据），未写分区"
            logger.info(report.skipped_reason)
            return report

        new = pl.concat(frames).select(INTRADAY_COLUMNS)
        report.rows = new.height
        report.returned_date = self._single_returned_date(new)
        if report.returned_date is None:
            report.skipped_reason = "源侧返回跨多个交易日，无法判定目标日，未写分区"
            logger.error(report.skipped_reason)
            self.state.save()
            return report
        if report.returned_date != target_date:
            report.skipped_reason = (
                f"源侧返回 {report.returned_date} 的 bar 而非目标日 {target_date}"
                "（今日很可能非交易日），未写分区"
            )
            logger.warning(report.skipped_reason)
            report.missing = self._no_data(requested_all)
            self.state.save()
            return report

        present = set(new["symbol"].to_list())
        report.symbols_with_data = len(present)
        report.missing = self._no_data(requested_all, present)
        report.partial = self._find_partial(new, present)

        # 日内线没有 tradestatus 可依据，停牌/半日市会让缺失率与部分字段偏高，
        # 所以门禁用 strict=False：critical（OHLC 逻辑、负量、非正价、缺列）仍然硬挡，
        # 软指标只登记不阻断。
        gate = run_quality_gate(new, strict=False, raise_on_fail=True)

        years = sorted({str(d.year) for d in new["date"].to_list()})
        for year in years:
            rows = self._merge_into_partition(year, new)
            if rows is not None:
                report.rows_by_partition[year] = rows

        self.state.last_captured = target_date.isoformat()
        self.state.save()
        soft = [r for r in gate.details["results"] if not r["passed"]]
        logger.info(report.summary() + (f"，质量软告警 {len(soft)} 项" if soft else ""))
        report.failed = dict(self.state.failed)
        return report

    def _no_data(self, requested: Sequence[str], present: set[str] | None = None) -> list[str]:
        """「当日没有 bar」的票：排除取数失败的票，两者不能混在一本账里。"""
        failed = set(self.state.failed)
        seen = present or set()
        return sorted(s for s in requested if s not in seen and s not in failed)

    def _batches(self, symbols: Sequence[str]) -> list[list[str]]:
        """切批交给源适配器做（上限是服务端硬约束），这里只保证不重复请求。"""
        batches = self.source.batches(symbols)
        return [[str(s) for s in b] for b in batches]

    @staticmethod
    def _single_returned_date(frame: pl.DataFrame) -> date | None:
        days = sorted(set(frame["date"].to_list()))
        return days[0] if len(days) == 1 else None

    def _find_partial(self, frame: pl.DataFrame, present: set[str]) -> dict[str, int]:
        """bar 根数少于应有根数的票。

        收盘后跑还少，通常意味着半天交易、尾盘临时停牌，或源侧漏发——
        不是致命错误，但必须能在报告里看到，否则下游按全天 bar 算就是错的。
        """
        expected = len(expected_bar_times(self.interval))
        counts = (
            frame.group_by("symbol")
            .agg(pl.len().alias("bars"))
            .filter(pl.col("symbol").is_in(present))
        )
        return {
            str(row["symbol"]): int(row["bars"])
            for row in counts.filter(pl.col("bars") < expected).iter_rows(named=True)
        }

    def _merge_into_partition(self, year: str, new: pl.DataFrame) -> int | None:
        """现有分区 + 新行按 (symbol, datetime) 去重（新行胜出）后原子重写。"""
        rows = new.filter(pl.col("date").dt.year() == int(year))
        if rows.height == 0:
            return None
        path = self.store.partition_dir(self.dataset, year) / PART_FILE_NAME
        merged = pl.concat([pl.read_parquet(path), rows]) if path.exists() else rows
        deduped = merged.unique(subset=JOIN_KEYS, keep="last").sort(JOIN_KEYS)
        replaced = merged.height - deduped.height
        if replaced:
            logger.info(f"{self.dataset}/{year}: 覆盖同键旧 bar {replaced} 条（重跑或盘中预取值）")
        return self.store.write_partition(
            self.dataset, year, deduped, source=self.source.name, sort_keys=SORT_KEYS
        ).rows
