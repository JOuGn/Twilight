"""A股约束条件（行业偏离、个股权重、Barra暴露）。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PortfolioConstraints:
    """组合约束配置。"""

    # 个股权重
    max_stock_weight: float = 0.10  # 单只最大 10%
    min_stock_weight: float = 0.00  # 允许空仓

    # 行业约束
    max_industry_deviation: float = 0.10  # 行业偏离上限 ±10%
    industry_weights: dict[str, float] = field(default_factory=dict)  # 基准行业权重

    # Barra 暴露约束
    max_factor_exposure: float = 1.0  # 单因子暴露上限
    factor_exposures: dict[str, tuple[float, float]] = field(default_factory=dict)

    # 持仓数量
    max_positions: int = 50
    min_positions: int = 5

    def validate_weights(self, weights: dict[str, float]) -> list[str]:
        """验证权重是否满足约束，返回违规列表。"""
        violations = []

        # 个股权重
        for symbol, w in weights.items():
            if w > self.max_stock_weight:
                violations.append(f"{symbol} 权重 {w:.2%} 超过上限 {self.max_stock_weight:.2%}")

        # 持仓数量
        n_positions = sum(1 for w in weights.values() if w > 0.001)
        if n_positions > self.max_positions:
            violations.append(f"持仓数 {n_positions} 超过上限 {self.max_positions}")
        if n_positions < self.min_positions:
            violations.append(f"持仓数 {n_positions} 低于下限 {self.min_positions}")

        # 权重总和
        total = sum(weights.values())
        if abs(total - 1.0) > 0.01:
            violations.append(f"权重总和 {total:.4f} 不等于 1")

        return violations

    def clip_weights(self, weights: dict[str, float]) -> dict[str, float]:
        """裁剪权重使其满足约束。"""
        # 裁剪个股权重
        clipped = {k: min(v, self.max_stock_weight) for k, v in weights.items()}

        # 归一化
        total = sum(clipped.values())
        if total > 0:
            clipped = {k: v / total for k, v in clipped.items()}

        return clipped
