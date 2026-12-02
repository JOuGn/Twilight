"""Barra 中间产物存储（暴露矩阵、协方差矩阵）。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import polars as pl

from twilight.core.storage import Storage


class BarraStore:
    """Barra 风险模型产物存储。"""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def save_exposure(self, dt: date, exposure_df: pl.DataFrame) -> Path:
        """保存因子暴露矩阵。"""
        rel_path = Path("barra") / f"exposure_{dt.isoformat()}.parquet"
        return self.storage.write_parquet(exposure_df, rel_path)

    def load_exposure(self, dt: date) -> pl.DataFrame:
        """加载因子暴露矩阵。"""
        rel_path = Path("barra") / f"exposure_{dt.isoformat()}.parquet"
        return self.storage.read_parquet(rel_path)

    def save_covariance(self, dt: date, cov_matrix: np.ndarray) -> Path:
        """保存协方差矩阵（numpy -> parquet）。"""
        df = pl.DataFrame({f"col_{i}": cov_matrix[:, i] for i in range(cov_matrix.shape[1])})
        rel_path = Path("barra") / f"covariance_{dt.isoformat()}.parquet"
        return self.storage.write_parquet(df, rel_path)

    def load_covariance(self, dt: date) -> np.ndarray:
        """加载协方差矩阵。"""
        rel_path = Path("barra") / f"covariance_{dt.isoformat()}.parquet"
        df = self.storage.read_parquet(rel_path)
        return df.to_numpy()

    def save_factor_returns(self, dt: date, returns_df: pl.DataFrame) -> Path:
        """保存因子收益率。"""
        rel_path = Path("barra") / f"factor_returns_{dt.isoformat()}.parquet"
        return self.storage.write_parquet(returns_df, rel_path)
