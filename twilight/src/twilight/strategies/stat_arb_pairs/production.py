"""统计套利策略 - 生产入口。

生产阶段：加载配对 → 监控价差 → 信号输出。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from twilight.core.logger import logger
from twilight.core.types import Frequency, Signal, SignalBatch, Stage
from twilight.strategies.base import BaseStrategy


class StatArbProduction(BaseStrategy):
    """统计套利策略 - 生产入口。"""

    name = "stat_arb_pairs"
    frequency = Frequency.DAILY

    def __init__(self, pairs_path: Path | None = None) -> None:
        super().__init__(stage=Stage.PRODUCTION)
        self.pairs_path = pairs_path
        self._loaded = False

    def research(self, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("生产入口不支持 research()，请使用 StatArbResearch")

    def production(self, run_date: date, **kwargs: Any) -> SignalBatch:
        """生产流程：

        1. 加载已确认的配对列表
        2. 计算当日价差 Z-Score
        3. 判断开平仓信号
        4. 输出信号
        """
        logger.info(f"[生产] 统计套利运行: {run_date}")

        # TODO: 加载配对、计算价差、生成信号
        signals: list[Signal] = []

        return SignalBatch(
            strategy=self.name,
            date=run_date,
            signals=signals,
            metadata={"pairs_path": str(self.pairs_path)},
        )
