"""因子值存储（Parquet 按日期分区）。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from twilight.core.storage import Storage


class FactorStore:
    """因子值持久化存储。

    存储格式: data/factors/{factor_name}/year={YYYY}/data.parquet
    """

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def save(self, factor_name: str, df: pl.DataFrame) -> Path:
        """保存因子值。

        Args:
            factor_name: 因子名称
            df: 因子数据 [symbol, date, value]
        """
        rel_path = Path("factors") / f"{factor_name}.parquet"
        return self.storage.write_parquet(df, rel_path)

    def load(self, factor_name: str) -> pl.DataFrame:
        """加载因子值。"""
        rel_path = Path("factors") / f"{factor_name}.parquet"
        return self.storage.read_parquet(rel_path)

    def load_range(
        self,
        factor_name: str,
        start_date: date,
        end_date: date,
    ) -> pl.DataFrame:
        """加载指定日期范围的因子值。"""
        df = self.load(factor_name)
        return df.filter((pl.col("date") >= start_date) & (pl.col("date") <= end_date))

    def exists(self, factor_name: str) -> bool:
        """检查因子是否已存储。"""
        return self.storage.exists(Path("factors") / f"{factor_name}.parquet")

    def list_stored(self) -> list[str]:
        """列出所有已存储的因子。"""
        factors_dir = self.storage.data_dir / "factors"
        if not factors_dir.exists():
            return []
        return [f.stem for f in factors_dir.glob("*.parquet")]
