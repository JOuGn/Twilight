"""统计套利策略 - 研究入口。

研究阶段：协整检验 + 配对选择 + 回测。
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

from twilight.core.logger import logger
from twilight.core.types import Frequency
from twilight.strategies.base import BaseStrategy


class StatArbResearch(BaseStrategy):
    """统计套利策略 - 研究入口。"""

    name = "stat_arb_pairs"
    frequency = Frequency.DAILY

    def research(self, **kwargs: Any) -> dict[str, Any]:
        """研究流程：

        1. 协整检验（Engle-Granger / Johansen）
        2. 配对选择（p值 < 0.05）
        3. 价差建模（均值回归速度）
        4. 回测验证（含交易成本）
        """
        lookback = kwargs.get("lookback_days", 120)
        significance = kwargs.get("significance_level", 0.05)

        logger.info(f"[研究] 统计套利: lookback={lookback}, sig={significance}")

        # TODO: 实际实现需要 DataProvider + 协整检验
        results = {
            "stage": self.stage.value,
            "status": "skeleton",
            "lookback_days": lookback,
        }

        logger.info(f"[研究] 完成: {results}")
        return results

    def production(self, run_date: date, **kwargs: Any) -> Any:
        """生产入口不应在研究类中调用。"""
        raise RuntimeError("研究入口不支持 production()，请使用 StatArbProduction")


def cointegration_test(series_a: np.ndarray, series_b: np.ndarray) -> dict[str, float]:
    """Engle-Granger 协整检验。

    Returns:
        {"statistic": ..., "p_value": ..., "hedge_ratio": ...}
    """
    from statsmodels.tsa.stattools import coint

    score, p_value, _ = coint(series_a, series_b)

    # 对冲比率（OLS 斜率）
    import statsmodels.api as sm

    X = sm.add_constant(series_b)
    model = sm.OLS(series_a, X).fit()
    hedge_ratio = float(model.params[1])

    return {"statistic": float(score), "p_value": float(p_value), "hedge_ratio": hedge_ratio}
