"""本地数据缓存管理。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from twilight.core.logger import logger


class DataCache:
    """本地 Parquet 缓存，避免重复从 Qlib 拉取。

    缓存路径: data/cache/{dataset}/{start}_{end}.parquet
    """

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_key(self, dataset: str, start: date, end: date) -> Path:
        return self.cache_dir / dataset / f"{start.isoformat()}_{end.isoformat()}.parquet"

    def get(self, dataset: str, start: date, end: date) -> pl.DataFrame | None:
        """尝试从缓存读取。"""
        path = self._cache_key(dataset, start, end)
        if path.exists():
            logger.debug(f"缓存命中: {path}")
            return pl.read_parquet(path)
        return None

    def put(self, dataset: str, start: date, end: date, df: pl.DataFrame) -> None:
        """写入缓存。"""
        path = self._cache_key(dataset, start, end)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.write_parquet(path)
        logger.debug(f"缓存写入: {path} ({df.height} 行)")

    def invalidate(self, dataset: str) -> None:
        """清除某数据集的全部缓存。"""
        dataset_dir = self.cache_dir / dataset
        if dataset_dir.exists():
            for f in dataset_dir.glob("*.parquet"):
                f.unlink()
            logger.info(f"缓存清除: {dataset}")

    def clear_all(self) -> None:
        """清除全部缓存。"""
        for f in self.cache_dir.rglob("*.parquet"):
            f.unlink()
        logger.info("全部缓存清除")
