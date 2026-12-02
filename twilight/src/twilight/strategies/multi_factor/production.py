"""多因子选股策略 - 生产入口。

生产阶段：加载模型 → 计算因子 → 风控检查 → 信号输出。
禁止：训练、调参、改因子组合。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from twilight.core.logger import logger
from twilight.core.types import Frequency, Signal, SignalBatch, Stage
from twilight.strategies.base import BaseStrategy


class MultiFactorProduction(BaseStrategy):
    """多因子选股策略 - 生产入口。"""

    name = "multi_factor"
    frequency = Frequency.DAILY

    def __init__(self, model_path: Path | None = None) -> None:
        super().__init__(stage=Stage.PRODUCTION)
        self.model_path = model_path
        self._model_loaded = False

    def research(self, **kwargs: Any) -> dict[str, Any]:
        """生产入口不支持研究操作。"""
        raise RuntimeError("生产入口不支持 research()，请使用 MultiFactorResearch")

    def production(self, run_date: date, **kwargs: Any) -> SignalBatch:
        """生产流程：

        1. 加载模型（因子组合 + 判断逻辑 + 权重方案，已固化）
        2. 计算模型对应的因子（只算模型需要的）
        3. 风控检查（Barra暴露、行业偏离、个股权重）
        4. 信号输出（选股 + 打分 + 权重）
        5. 统计/通知
        """
        logger.info(f"[生产] 多因子策略运行: {run_date}")

        # 1. 加载模型
        if not self._model_loaded:
            logger.info("[生产] 加载固化模型...")
            # TODO: 从 model_path 加载模型
            self._model_loaded = True

        # 2. 计算因子（只算模型需要的）
        # TODO: 调用 factors.compute_factors()

        # 3. 风控检查
        # TODO: 调用 risk 模块检查 Barra 暴露

        # 4. 信号输出
        # TODO: 生成实际信号
        signals: list[Signal] = []

        batch = SignalBatch(
            strategy=self.name,
            date=run_date,
            signals=signals,
            metadata={"model_path": str(self.model_path), "stage": "production"},
        )

        logger.info(f"[生产] 信号输出: {len(signals)} 只股票")
        return batch
