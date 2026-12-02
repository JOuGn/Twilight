"""Model 基类：研究/生产共享接口。

研究阶段调用 train()，生产阶段只允许 load() + predict()。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import polars as pl

from twilight.core.logger import logger
from twilight.core.types import ModelMeta


class BaseModel(ABC):
    """模型基类。

    固化产物 = 因子组合 + 判断逻辑 + 权重方案 + 频率标注。
    """

    def __init__(self, meta: ModelMeta | None = None) -> None:
        self.meta = meta
        self._trained = False

    @abstractmethod
    def train(self, data: pl.DataFrame, **kwargs: Any) -> dict[str, Any]:
        """研究阶段：训练模型。

        Returns:
            训练指标
        """
        ...

    @abstractmethod
    def predict(self, data: pl.DataFrame) -> pl.DataFrame:
        """生产阶段：预测/打分。

        Returns:
            [symbol, date, score]
        """
        ...

    def save(self, path: Path) -> None:
        """保存模型（研究 → 生产交接）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._save_impl(path)
        logger.info(f"模型保存: {path}")

    def load(self, path: Path) -> None:
        """加载模型（生产阶段）。"""
        if not path.exists():
            raise FileNotFoundError(f"模型文件不存在: {path}")
        self._load_impl(path)
        self._trained = True
        logger.info(f"模型加载: {path}")

    @abstractmethod
    def _save_impl(self, path: Path) -> None: ...

    @abstractmethod
    def _load_impl(self, path: Path) -> None: ...

    @property
    def is_trained(self) -> bool:
        return self._trained
