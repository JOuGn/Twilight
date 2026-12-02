"""多因子选股策略 - 研究入口。

研究阶段：因子筛选 + 组合训练 + 回测。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from twilight.core.logger import logger
from twilight.core.types import Frequency
from twilight.strategies.base import BaseStrategy


class MultiFactorResearch(BaseStrategy):
    """多因子选股策略 - 研究入口。"""

    name = "multi_factor"
    frequency = Frequency.DAILY

    def research(self, **kwargs: Any) -> dict[str, Any]:
        """研究流程：

        1. 单因子统计检验（IC/IR、t检验）
        2. 因子组合设计（相关性、正交性）
        3. 组合优化训练（权重分配）
        4. 回测验证（单因子 + 组合）
        """

        start_date = kwargs.get("start_date", date(2020, 1, 1))
        end_date = kwargs.get("end_date", date(2025, 12, 31))
        factor_names = kwargs.get("factors", ["MOM_20", "VOL_20", "LN_CAP"])

        logger.info(f"[研究] 多因子策略: {factor_names}, {start_date} ~ {end_date}")

        # TODO: 实际实现需要 DataProvider + FactorStore
        # 此处为骨架代码，展示研究流程结构

        results = {
            "factors_tested": factor_names,
            "stage": self.stage.value,
            "status": "skeleton",
        }

        logger.info(f"[研究] 完成: {results}")
        return results

    def production(self, run_date: date, **kwargs: Any) -> Any:
        """生产入口不应在研究类中调用。"""
        raise RuntimeError("研究入口不支持 production()，请使用 MultiFactorProduction")
