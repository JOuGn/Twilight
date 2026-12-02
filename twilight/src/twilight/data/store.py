"""行情分区存储：Hive 风格 dt=YYYY 目录 + 抗中断写入协议。

写入顺序固定为 临时文件 -> fsync -> 魔数/行数/校验和自检 -> 原子替换 -> 登记 manifest。
中途任何一步失败都只留下 .tmp，不会产生"看起来存在但内容不完整"的分区。
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from twilight.core.logger import logger
from twilight.data.manifest import Manifest, PartitionRecord, checksum_file, utc_now_stamp

PARQUET_MAGIC = b"PAR1"
PARTITION_KEY = "dt"
PARTITION_PREFIX = f"{PARTITION_KEY}="
PART_FILE_NAME = "part-0.parquet"
TMP_SUFFIX = ".parquet.tmp"
META_DIR = "_meta"
SORT_KEYS = ("symbol", "date")


@dataclass(frozen=True)
class VerifyProblem:
    """一处完整性偏差。"""

    dataset: str
    partition: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.dataset}/{self.partition}] {self.detail}"


def _tail_magic(path: Path) -> bytes:
    with path.open("rb") as fh:
        if fh.seek(0, os.SEEK_END) < len(PARQUET_MAGIC):
            return b""
        fh.seek(-len(PARQUET_MAGIC), os.SEEK_END)
        return fh.read()


class PartitionStore:
    """按分区读写行情数据，并把每次写入登记进 manifest。"""

    def __init__(self, market_root: Path, *, schema_version: int = 1) -> None:
        self.market_root = Path(market_root)
        self.market_root.mkdir(parents=True, exist_ok=True)
        self.schema_version = schema_version
        self.manifest = Manifest(self.market_root / META_DIR / "manifest.yaml")

    def partition_dir(self, dataset: str, partition: str) -> Path:
        return self.market_root / dataset / f"{PARTITION_PREFIX}{partition}"

    def write_partition(
        self,
        dataset: str,
        partition: str,
        df: pl.DataFrame,
        *,
        source: str,
        issues: Sequence[str] = (),
        sort_keys: Sequence[str] = SORT_KEYS,
    ) -> PartitionRecord:
        """原子写入一个分区，返回已登记的记录。

        sort_keys 可按数据集覆盖：日线是 (symbol, date)，日内线必须是 (symbol, datetime)，
        靠 datetime 定 bar 顺序，不能用 date（同一天多根 bar 会被打成任意序）。
        """
        if df.height == 0:
            raise ValueError(f"拒绝写入空分区: {dataset}/{partition}")

        out_dir = self.partition_dir(dataset, partition)
        out_dir.mkdir(parents=True, exist_ok=True)
        final = out_dir / PART_FILE_NAME
        tmp = out_dir / f"{PART_FILE_NAME}{TMP_SUFFIX}"

        payload = df.sort([c for c in sort_keys if c in df.columns])
        try:
            payload.write_parquet(tmp)
            # Windows 上 os.fsync 要求可写句柄，只读句柄会 EBADF
            with tmp.open("r+b") as fh:
                fh.flush()
                os.fsync(fh.fileno())

            if _tail_magic(tmp) != PARQUET_MAGIC:
                raise OSError(f"临时文件 footer 魔数不符: {tmp}")
            rows = pl.scan_parquet(tmp).select(pl.len()).collect().item()
            if rows != payload.height:
                raise ValueError(f"落盘行数不符: 期望 {payload.height}, 实际 {rows}")

            record = PartitionRecord(
                dataset=dataset,
                partition=partition,
                file=(final.relative_to(self.market_root)).as_posix(),
                rows=rows,
                bytes=tmp.stat().st_size,
                checksum=checksum_file(tmp),
                source=source,
                schema_version=self.schema_version,
                written_at=utc_now_stamp(),
                issues=tuple(issues),
            )
            os.replace(tmp, final)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

        self.manifest.upsert(record)
        logger.info(f"分区写入完成: {dataset}/{partition} {record.rows} 行, {record.bytes} B")
        return record

    def scan(
        self,
        dataset: str,
        start_year: int | None = None,
        end_year: int | None = None,
    ) -> pl.LazyFrame:
        """按 manifest 登记的分区扫描，年份区间闭区间过滤。"""
        files: list[str] = []
        for record in self.manifest.records(dataset):
            year = int(record.partition[:4])
            if start_year is not None and year < start_year:
                continue
            if end_year is not None and year > end_year:
                continue
            files.append(str(self.market_root / record.file))

        if not files:
            raise FileNotFoundError(
                f"{dataset} 没有可用分区"
                + (f"（区间 {start_year}-{end_year}）" if start_year or end_year else "")
            )
        # 钉住 dt 为字符串：默认推断会读成 Int64，与 manifest 的分区键和 DuckDB 视图口径都不一致
        return pl.scan_parquet(files, hive_partitioning=True, hive_schema={PARTITION_KEY: pl.Utf8})

    def verify(self, dataset: str | None = None) -> list[VerifyProblem]:
        """把磁盘实况与 manifest 对账。返回问题清单，空列表表示一致。"""
        records = self.manifest.records(dataset)
        problems = [problem for record in records for problem in self._verify_record(record)]
        problems.extend(self._find_strays(dataset, records))
        return problems

    def _verify_record(self, record: PartitionRecord) -> list[VerifyProblem]:
        def problem(detail: str) -> VerifyProblem:
            return VerifyProblem(record.dataset, record.partition, detail)

        path = self.market_root / record.file
        if not path.exists():
            return [problem("分区文件缺失")]

        problems: list[VerifyProblem] = []
        size = path.stat().st_size
        if size != record.bytes:
            problems.append(problem(f"字节数不符: 登记 {record.bytes}, 实际 {size}"))

        # 魔数或校验和任一不符即判定内容不可信，后续按内容读取没有意义
        if _tail_magic(path) != PARQUET_MAGIC:
            return [*problems, problem("Parquet footer 魔数不符（截断或覆盖）")]
        if checksum_file(path) != record.checksum:
            return [*problems, problem("校验和不符（内容被改写）")]

        try:
            rows = pl.scan_parquet(path).select(pl.len()).collect().item()
        except Exception as exc:
            return [*problems, problem(f"分区无法读取: {type(exc).__name__}")]

        if rows != record.rows:
            problems.append(problem(f"行数不符: 登记 {record.rows}, 实际 {rows}"))
        if record.schema_version != self.schema_version:
            expected = f"当前 {self.schema_version}"
            problems.append(problem(f"schema 版本 {record.schema_version} != {expected}"))
        return problems

    def _find_strays(
        self, dataset: str | None, records: list[PartitionRecord]
    ) -> list[VerifyProblem]:
        """发现磁盘上有、manifest 里没登记的分区，以及崩溃残留的 .tmp。"""
        problems: list[VerifyProblem] = []
        registered = {(r.dataset, r.partition) for r in records}

        for entry in sorted(self.market_root.iterdir()):
            if not entry.is_dir() or entry.name == META_DIR:
                continue
            if dataset is not None and entry.name != dataset:
                continue
            for part_dir in sorted(entry.glob(f"{PARTITION_PREFIX}*")):
                partition = part_dir.name.removeprefix(PARTITION_PREFIX)
                if (entry.name, partition) not in registered:
                    problems.append(VerifyProblem(entry.name, partition, "分区未登记进 manifest"))

        for tmp in sorted(self.market_root.rglob(f"*{TMP_SUFFIX}")):
            parts = tmp.relative_to(self.market_root).parts
            ds = parts[0] if len(parts) > 1 else ""
            partition = parts[1].removeprefix(PARTITION_PREFIX) if len(parts) > 1 else ""
            if dataset is not None and ds != dataset:
                continue
            problems.append(VerifyProblem(ds, partition, f"残留临时文件未清理: {tmp.name}"))

        return problems
