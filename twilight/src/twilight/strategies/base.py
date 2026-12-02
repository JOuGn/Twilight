"""策略基类 + 生命周期管理。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import Any

from twilight.core.logger import logger
from twilight.core.types import Frequency, SignalBatch, Stage


class BaseStrategy(ABC):
    """策略基类。

    每个策略包含：
    - research(): 研究入口（因子筛选 + 组合训练 + 回测）
    - production(): 生产入口（加载 + 计算 + 风控 + 信号）
    - 生命周期管理（exploration → validation → production）
    """

    name: str = "base"
    frequency: Frequency = Frequency.DAILY

    def __init__(self, stage: Stage = Stage.EXPLORATION) -> None:
        self.stage = stage

    @abstractmethod
    def research(self, **kwargs: Any) -> dict[str, Any]:
        """研究入口：因子筛选 + 组合训练 + 回测。

        研究阶段允许：训练、调参、改因子组合。
        """
        ...

    @abstractmethod
    def production(self, run_date: date, **kwargs: Any) -> SignalBatch:
        """生产入口：加载 + 计算因子 + 风控 + 信号输出。

        生产阶段禁止：训练、调参、改因子组合。
        """
        ...

    def promote(self, target_stage: Stage) -> None:
        """阶段提升。"""
        valid_transitions = {
            Stage.EXPLORATION: [Stage.VALIDATION],
            Stage.VALIDATION: [Stage.PRODUCTION],
            Stage.PRODUCTION: [],
        }
        if target_stage not in valid_transitions.get(self.stage, []):
            raise ValueError(f"不能从 {self.stage.value} 提升到 {target_stage.value}")

        logger.info(f"策略 [{self.name}] 阶段提升: {self.stage.value} → {target_stage.value}")
        self.stage = target_stage

    def __repr__(self) -> str:
        return f"<Strategy: {self.name} ({self.stage.value})>"
