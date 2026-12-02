"""回测结果存储（净值曲线、持仓记录）。"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from twilight.core.storage import Storage


class BacktestStore:
    """回测结果持久化。"""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def save_nav(self, strategy: str, nav_df: pl.DataFrame) -> Path:
        """保存净值曲线。"""
        rel_path = Path("backtest") / f"{strategy}_nav.parquet"
        return self.storage.write_parquet(nav_df, rel_path)

    def load_nav(self, strategy: str) -> pl.DataFrame:
        """加载净值曲线。"""
        rel_path = Path("backtest") / f"{strategy}_nav.parquet"
        return self.storage.read_parquet(rel_path)

    def save_holdings(self, strategy: str, holdings_df: pl.DataFrame) -> Path:
        """保存持仓记录。"""
        rel_path = Path("backtest") / f"{strategy}_holdings.parquet"
        return self.storage.write_parquet(holdings_df, rel_path)

    def load_holdings(self, strategy: str) -> pl.DataFrame:
        """加载持仓记录。"""
        rel_path = Path("backtest") / f"{strategy}_holdings.parquet"
        return self.storage.read_parquet(rel_path)
