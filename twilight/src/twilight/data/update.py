"""日线增量更新：只取窗口内的交易日行，与既有年分区合并去重后整分区重写。

与 backfill 的分工：backfill 逐票拉全历史、按年归并（一次性）；update 每天发窄区间请求
（实测 5561 只全池约 12 分钟），读现有分区 + 新行按 (symbol,date) 去重，新行优先。
直接拿 consolidate 当日常更新用是错的：它会整分区覆盖，把窗口外的历史抹掉。

同日重复执行会被"无新交易日"门禁跳过（不空跑全池）；要强制回补最新已入库日，
把 --date 指到下一个交易日，窗口会连带重发它前面的若干天。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import yaml

from twilight.core.atomic import atomic_write_bytes
from twilight.core.logger import logger
from twilight.data.backfill import MAX_CONSECUTIVE_FAILURES, RAW_DATASET
from twilight.data.manifest import utc_now_stamp
from twilight.data.quality import run_quality_gate
from twilight.data.sources.base import BarsSource
from twilight.data.store import PART_FILE_NAME, PartitionStore

UPDATE_STATE_VERSION = 1
DEFAULT_LOOKBACK_DAYS = 10
JOIN_KEYS = ["symbol", "date"]


@dataclass
class UpdateReport:
    """一次增量更新的结果，供 CLI 打印和调度日志判读。"""

    start: date
    end: date
    target_dates: list[date] = field(default_factory=list)
    fetched: int = 0
    failed: dict[str, str] = field(default_factory=dict)
    rows_by_year: dict[str, int] = field(default_factory=dict)
    added_rows: int = 0
    skipped_reason: str | None = None
    aborted: bool = False

    @property
    def ok(self) -> bool:
        return not self.aborted and not self.failed


class UpdateState:
    """增量更新的失败登记与最近一次目标区间。"""

    def __init__(self, path: Path, dataset: str) -> None:
        self.path = Path(path)
        self.dataset = dataset
        self.failed: dict[str, str] = {}
        self.last_end: str | None = None
        if self.path.exists():
            with self.path.open(encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            self.failed = dict(data.get("failed") or {})
            self.last_end = data.get("last_end")

    def save(self) -> None:
        payload = {
            "version": UPDATE_STATE_VERSION,
            "dataset": self.dataset,
            "updated_at": utc_now_stamp(),
            "last_end": self.last_end,
            "failed": dict(sorted(self.failed.items())),
        }
        atomic_write_bytes(
            self.path, yaml.safe_dump(payload, allow_unicode=True, sort_keys=True).encode("utf-8")
        )


class BarsUpdater:
    """把 [start, end] 窗口内的日线补进 raw 年分区。"""

    def __init__(
        self,
        store: PartitionStore,
        source: BarsSource,
        *,
        dataset: str = RAW_DATASET,
        max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
    ) -> None:
        self.store = store
        self.source = source
        self.dataset = dataset
        self.max_consecutive_failures = max_consecutive_failures
        self.state = UpdateState(store.market_root / "_meta" / f"{dataset}_update.yaml", dataset)

    def latest_stored_date(self) -> date | None:
        """已入库的最大交易日，用来决定要不要补窗口。"""
        years = [int(r.partition[:4]) for r in self.store.manifest.records(self.dataset)]
        if not years:
            return None
        latest = (
            self.store.scan(self.dataset, start_year=max(years))
            .select(pl.col("date").max())
            .collect()
            .item()
        )
        return latest

    def window(
        self, run_date: date, lookback_days: int, latest: date | None
    ) -> tuple[date, date, list[date]]:
        """取数窗口 = [min(已入库最大日, run_date-lookback), run_date]，再与交易日历求交。

        下界刻意含已入库最大日：源端当天补发或修订数据时，这一行会被覆盖而不是留下旧值。
        """
        floor = run_date - timedelta(days=lookback_days)
        start = max(min(latest or run_date, floor), date(1990, 1, 1))
        trading = [d for d in self.source.fetch_calendar(start, run_date) if start <= d <= run_date]
        return start, run_date, sorted(set(trading))

    def run(
        self,
        symbols: Sequence[str],
        run_date: date,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        strict_gate: bool = True,
    ) -> UpdateReport:
        """strict_gate=False 只挡 critical 检查。

        为什么需要这个开关：iFinD 的日频应答结构里没有停牌标记与 ST 标记，落地行的
        tradestatus/is_st 恒为 null，两列就占 13 列的 15.4%，会被按 baostock 口径标定的
        缺失率软检查判死。这里既不能为了过门禁去瞎填这两列，也不该把阈值改松（那会连带
        削弱 baostock 链路的真退化检测），所以把"这个源的契约里哪些列可以空"交给调用方
        显式声明。critical（OHLC 逻辑、负量、非正价、缺列）在任何档位都仍然硬挡。
        """
        latest = self.latest_stored_date()
        start, end, target_dates = self.window(run_date, lookback_days, latest)
        report = UpdateReport(start=start, end=end, target_dates=target_dates)
        if not target_dates:
            report.skipped_reason = f"{start}~{end} 无交易日，无需更新"
            logger.info(report.skipped_reason)
            return report
        if latest and max(target_dates) <= latest:
            report.skipped_reason = f"窗口内无新交易日（已入库至 {latest}），无需更新"
            logger.info(report.skipped_reason)
            return report

        # 每次重算：增量作业没有水位线，全股票池每天都会试一遍，留存旧失败只会让调度长期报红
        self.state.failed = {}
        frames: list[pl.DataFrame] = []
        consecutive_failures = 0
        for symbol in symbols:
            try:
                bars = self.source.fetch_bars(symbol, start, end)
            except Exception as exc:
                self.state.failed[symbol] = f"{type(exc).__name__}: {exc}"
                consecutive_failures += 1
                logger.warning(f"增量取数失败并登记: {symbol} -> {self.state.failed[symbol]}")
                if consecutive_failures >= self.max_consecutive_failures:
                    report.aborted = True
                    report.fetched = len(frames)
                    report.failed = dict(self.state.failed)
                    self.state.save()
                    logger.error(
                        f"连续 {consecutive_failures} 只失败，判定为会话/网络故障，增量更新中止"
                    )
                    return report
            else:
                self.state.failed.pop(symbol, None)
                consecutive_failures = 0
                report.fetched += 1
                if bars.height:
                    frames.append(bars)

        new = pl.concat(frames) if frames else pl.DataFrame()
        report.added_rows = new.height
        # 门禁放在合并前：坏行一旦并进年分区就得整分区回滚，此时还只是一批待写数据
        if new.height:
            if not strict_gate:
                logger.warning(f"{self.dataset}: 质量门禁降级为只挡 critical（源契约允许空列）")
            run_quality_gate(new, strict=strict_gate)
        years = sorted({d.year for d in target_dates})
        for year in years:
            rows = self._merge_into_partition(str(year), new)
            if rows is not None:
                report.rows_by_year[str(year)] = rows
        self.state.last_end = end.isoformat()
        self.state.save()
        logger.info(
            f"增量更新完成: 目标交易日 {len(target_dates)} 个, 取数 {report.fetched} 只, "
            f"新行 {report.added_rows}, 分区 {report.rows_by_year}"
        )
        report.failed = dict(self.state.failed)
        return report

    def _merge_into_partition(self, year: str, new: pl.DataFrame) -> int | None:
        """现有分区 + 新行按 (symbol,date) 去重（新行胜出）后原子重写；该年无新行就不动分区。"""
        part = new.filter(pl.col("date").dt.year() == int(year)) if new.height else None
        if part is None or part.height == 0:
            return None

        path = self.store.partition_dir(self.dataset, year) / PART_FILE_NAME
        merged = pl.concat([pl.read_parquet(path), part]) if path.exists() else part
        deduped = merged.unique(subset=JOIN_KEYS, keep="last").sort(JOIN_KEYS)
        replaced = merged.height - deduped.height
        if replaced:
            logger.info(f"{self.dataset}/{year}: 覆盖同键旧行 {replaced} 条（源端修订或重复请求）")
        return self.store.write_partition(
            self.dataset, year, deduped, source=self.source.name
        ).rows
