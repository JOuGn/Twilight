"""再平衡策略（定期/阈值触发）。"""

from __future__ import annotations

from datetime import date

from twilight.core.logger import logger


class Rebalancer:
    """再平衡决策器。

    支持两种触发方式：
    - 定期：每 N 天再平衡
    - 阈值：权重偏离超过阈值时再平衡
    """

    def __init__(
        self,
        method: str = "periodic",
        period_days: int = 5,
        drift_threshold: float = 0.05,
    ) -> None:
        """
        Args:
            method: "periodic" 或 "threshold"
            period_days: 定期再平衡间隔（天）
            drift_threshold: 权重偏离阈值
        """
        self.method = method
        self.period_days = period_days
        self.drift_threshold = drift_threshold
        self._last_rebalance: date | None = None

    def should_rebalance(
        self,
        current_date: date,
        current_weights: dict[str, float] | None = None,
        target_weights: dict[str, float] | None = None,
    ) -> bool:
        """判断是否需要再平衡。"""
        if self.method == "periodic":
            return self._check_periodic(current_date)
        elif self.method == "threshold":
            return self._check_threshold(current_weights, target_weights)
        return False

    def _check_periodic(self, current_date: date) -> bool:
        """定期检查。"""
        if self._last_rebalance is None:
            return True
        days_since = (current_date - self._last_rebalance).days
        return days_since >= self.period_days

    def _check_threshold(
        self,
        current_weights: dict[str, float] | None,
        target_weights: dict[str, float] | None,
    ) -> bool:
        """阈值检查：任一股票权重偏离超过阈值。"""
        if not current_weights or not target_weights:
            return True

        all_symbols = set(list(current_weights.keys()) + list(target_weights.keys()))
        max_drift = max(
            abs(current_weights.get(s, 0) - target_weights.get(s, 0)) for s in all_symbols
        )
        return max_drift > self.drift_threshold

    def mark_rebalanced(self, dt: date) -> None:
        """标记已再平衡。"""
        self._last_rebalance = dt
        logger.debug(f"再平衡标记: {dt}")
