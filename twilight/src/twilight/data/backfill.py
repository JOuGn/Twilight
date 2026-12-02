"""日线回填作业：按票串行拉取 → 批次暂存 → 按年原子落分区。

baostock 单票全区间 3-10 秒，全量 5561 只约 10 小时，所以这里必须做到：
可断点续跑（水位线）、失败逐票登记不静默跳过、崩溃后不产生半成品分区。
"""

from __future__ import annotations

import os
import re
import shutil
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import polars as pl
import yaml

from twilight.core.atomic import atomic_write_bytes
from twilight.core.logger import logger
from twilight.data.manifest import utc_now_stamp
from twilight.data.quality import run_quality_gate
from twilight.data.sources.base import BarsSource
from twilight.data.store import PART_FILE_NAME, PartitionStore

STATE_VERSION = 1
RAW_DATASET = "daily_bars_raw"
PARQUET_SUFFIX = ".parquet"
STAGING_TMP_SUFFIX = ".tmp"
MAX_CONSECUTIVE_FAILURES = 10
ARCHIVE_ROOT_NAME = "archive"
ARCHIVE_KEEP = 1
ARCHIVE_MAX_AGE_DAYS = 30
# 归档目录名来自 utc_now_stamp，形如 2026-10-05T0112320000（时分秒 6 位 + 时区偏移 4 位）；
# 清理只认这个形状，别的名字一律不碰
ARCHIVE_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{6,10}$")


def prune_archives(
    archive_root: Path,
    *,
    keep: int = ARCHIVE_KEEP,
    max_age_days: int = ARCHIVE_MAX_AGE_DAYS,
    now: float | None = None,
) -> list[str]:
    """按「份数 + 年龄」双上限清理归并归档，返回被删掉的目录名。

    归档是整分区重写前的临时回退点，分区一旦通过 verify 就与 in-place 数据完全重复，
    留一份足够；先按年龄淘汰过期份，再按份数保留最新的 keep 份。
    """
    root = Path(archive_root)
    if not root.exists():
        return []

    candidates = [p for p in root.iterdir() if p.is_dir() and ARCHIVE_NAME_RE.match(p.name)]
    if not candidates:
        return []

    timestamp = time.time() if now is None else now
    horizon = timestamp - max_age_days * 86400
    removed: list[str] = []
    for path in candidates:
        if path.stat().st_mtime < horizon:
            shutil.rmtree(path)
            removed.append(path.name)

    fresh = sorted(
        (p for p in candidates if p.name not in removed),
        key=lambda p: p.name,
        reverse=True,
    )
    for path in fresh[keep:]:
        shutil.rmtree(path)
        removed.append(path.name)

    if removed:
        logger.info(f"归档清理: 删除 {removed}, 保留最新 {keep} 份且不超过 {max_age_days} 天")
    return sorted(removed)


class BackfillState:
    """已完成/已失败的票号清单。"""

    def __init__(self, path: Path, dataset: str) -> None:
        self.path = Path(path)
        self.dataset = dataset
        self.done: list[str] = []
        self.failed: dict[str, str] = {}
        self.last_batch = 0
        if self.path.exists():
            with self.path.open(encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            self.done = list(data.get("done") or [])
            self.failed = dict(data.get("failed") or {})
            self.last_batch = int(data.get("last_batch") or 0)

    def save(self) -> None:
        payload = {
            "version": STATE_VERSION,
            "dataset": self.dataset,
            "updated_at": utc_now_stamp(),
            "done": sorted(set(self.done)),
            "failed": dict(sorted(self.failed.items())),
            "last_batch": self.last_batch,
        }
        text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=True)
        atomic_write_bytes(self.path, text.encode("utf-8"))


class BarsBackfill:
    """把某个票号区间的原始日线从取数源搬到 raw 分区。"""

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
        self.abort_reason: str | None = None
        self.staging_dir = store.market_root / "_staging" / dataset
        self.state = BackfillState(store.market_root / "_meta" / f"{dataset}_state.yaml", dataset)

    def pending(self, symbols: Sequence[str]) -> list[str]:
        """跳过已完成票；失败票不在 done 里，因此允许重试。"""
        done = set(self.state.done)
        return [s for s in symbols if s not in done]

    def run(
        self,
        symbols: Sequence[str],
        start: date,
        end: date,
        *,
        batch_size: int = 200,
        force: bool = False,
    ) -> int:
        """返回本次成功拉取的票数。批次落暂存区，不直接写分区。

        force=True 时忽略 done 登记、按传入清单重拉：done 只记"这只票拉过"，
        不记拉的是哪个区间，所以历史中段出现缺口时只能整票重拉（补数场景）。
        连续失败到阈值就熔断：会话整体失效时逐票重试会在同一秒内把全市场标成 failed，
        作业还以 exit 0 「成功」结束，等于把采集故障伪装成数据缺失。
        """
        todo = list(symbols) if force else self.pending(symbols)
        logger.info(f"回填开始: 待办 {len(todo)} 只, 区间 {start}~{end}")

        buffer: list[pl.DataFrame] = []
        fetched = 0
        consecutive_failures = 0
        index = 0
        for index, symbol in enumerate(todo, start=1):
            try:
                bars = self.source.fetch_bars(symbol, start, end)
            except Exception as exc:
                self.state.failed[symbol] = f"{type(exc).__name__}: {exc}"
                consecutive_failures += 1
                logger.warning(f"取数失败并登记: {symbol} -> {self.state.failed[symbol]}")
                if consecutive_failures >= self.max_consecutive_failures:
                    self.abort_reason = (
                        f"连续 {consecutive_failures} 只取数失败，判定为会话/网络故障，作业中止"
                    )
                    logger.error(f"{self.abort_reason}，最后失败票 {symbol}")
                    break
            else:
                self.state.failed.pop(symbol, None)
                self.state.done.append(symbol)
                consecutive_failures = 0
                if bars.height:
                    buffer.append(bars)
                fetched += 1

            if len(buffer) >= batch_size or index == len(todo):
                self._flush(buffer)
                buffer = []
                self.state.save()
                logger.info(f"回填进度 {index}/{len(todo)}, 已暂存批次 {self.state.last_batch}")

        else:
            # 只有跑完整个待办列表才算正常结束；熔断时不冲刷，未完成票留在 pending 里等重跑
            self.state.save()
            return fetched

        self._flush(buffer)
        self.state.save()
        logger.error(f"熔断中止: 停在第 {index}/{len(todo)} 只, 已暂存批次 {self.state.last_batch}")
        return fetched

    def _flush(self, buffer: list[pl.DataFrame]) -> None:
        """批次文件也走 临时文件 -> 原子替换，半截 parquet 不能混进暂存区。"""
        if not buffer:
            return
        batch = pl.concat(buffer)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.state.last_batch += 1
        path = self.staging_dir / f"batch_{self.state.last_batch:05d}{PARQUET_SUFFIX}"
        tmp = self.staging_dir / f"{path.name}{STAGING_TMP_SUFFIX}"
        try:
            batch.write_parquet(tmp)
            os.replace(tmp, path)
        except Exception:
            tmp.unlink(missing_ok=True)
            self.state.last_batch -= 1
            raise
        logger.info(f"暂存批次: {path.name} {batch.height} 行")

    def _partition_losses(self, with_year: pl.DataFrame) -> dict[str, tuple[int, list[str]]]:
        """本批将覆盖掉的、却没被本批覆盖到的 (symbol,date) 行数。

        判据是键集差，不看内容：只要旧分区里某个 (symbol,date) 这批没有，整分区重写就会
        把它抹掉。返回 {年份: (丢失行数, 示例票号)}，空字典表示本批完整覆盖既有分区。
        """
        losses: dict[str, tuple[int, list[str]]] = {}
        for frame in with_year.partition_by("_year"):
            year = str(frame.item(0, "_year"))
            path = self.store.partition_dir(self.dataset, year) / PART_FILE_NAME
            if not path.exists():
                continue
            existing = pl.read_parquet(path, columns=["symbol", "date"])
            keys = frame.select(["symbol", "date"])
            lost = existing.join(keys, on=["symbol", "date"], how="anti")
            if lost.height:
                losses[year] = (lost.height, sorted(set(lost["symbol"].to_list()))[:3])
        return losses

    def consolidate(
        self,
        *,
        strict_gate: bool = True,
        overwrite_existing: bool = False,
        merge_existing: bool = False,
    ) -> dict[str, int]:
        """把暂存批次归并成 dt=YYYY 分区；已存在的年分区会被整分区重写。

        strict_gate 的含义见 update.BarsUpdater.run：源契约里允许为空的列（iFinD 的
        tradestatus/is_st）会让缺失率软检查超阈，critical 检查在任何档位都仍然硬挡。

        overwrite_existing：整分区重写意味着"本批没覆盖到的 (symbol,date) 会消失"。
        只做部分票号的回填（试点、--limit、单源补票）撞上已有分区时必须先报出来，
        否则一次窄范围 backfill 就把全市场历史抹成几只票的，而作业仍以成功结束。

        merge_existing：按 (symbol,date) 与既有分区合并，本批行覆盖同键旧行。
        补单票历史缺口走这条：既不会丢其它票，也不会因整分区重写触发上面的守卫。
        """
        if overwrite_existing and merge_existing:
            raise ValueError("overwrite_existing 与 merge_existing 互斥")

        files = sorted(self.staging_dir.glob(f"batch_*{PARQUET_SUFFIX}"))
        if not files:
            raise FileNotFoundError(f"暂存区没有批次文件: {self.staging_dir}")

        staged = pl.concat([pl.scan_parquet(f) for f in files]).collect()
        if staged.height == 0:
            raise ValueError(f"暂存批次里没有数据行: {self.staging_dir}")

        # 归并前门禁：整批坏数据在这里挡住，年分区保持原样、暂存区也不归档，
        # 修好源端后可直接重跑 consolidate
        run_quality_gate(staged, strict=strict_gate)

        with_year = staged.with_columns(pl.col("date").dt.year().cast(pl.Utf8).alias("_year"))
        losses = {} if merge_existing else self._partition_losses(with_year)
        if losses and not overwrite_existing:
            detail = "; ".join(
                f"{year}: 丢 {rows} 行（例 {', '.join(samples)}）"
                for year, (rows, samples) in sorted(losses.items())
            )
            raise RuntimeError(
                f"{self.dataset} 归并会整分区覆盖，本批未覆盖到的历史行会消失 -> {detail}。"
                "日常补数请用 data update（按 (symbol,date) 合并，不整分区覆盖）；"
                "确认要整分区重建再加 overwrite_existing"
            )
        written: dict[str, int] = {}
        for frame in with_year.partition_by("_year"):
            year = str(frame.item(0, "_year"))
            frame = frame.drop("_year")
            path = self.store.partition_dir(self.dataset, year) / PART_FILE_NAME
            if merge_existing and path.exists():
                existing = pl.read_parquet(path)
                frame = pl.concat([existing.select(frame.columns), frame], how="vertical")
                # 新行在尾部，keep="last" 即"本批覆盖旧值"
                frame = frame.unique(subset=["symbol", "date"], keep="last", maintain_order=True)
            record = self.store.write_partition(self.dataset, year, frame, source=self.source.name)
            written[year] = record.rows

        stamp = utc_now_stamp().replace(":", "").replace("+", "")
        archive = self.staging_dir.parent / ARCHIVE_ROOT_NAME / stamp
        archive.parent.mkdir(parents=True, exist_ok=True)
        self.staging_dir.rename(archive)
        pruned = prune_archives(archive.parent)
        logger.info(
            f"归并完成: {written} 总行数 {sum(written.values())}, 批次已归档到 {archive}"
            + (f", 清理旧归档 {pruned}" if pruned else "")
        )
        return written
