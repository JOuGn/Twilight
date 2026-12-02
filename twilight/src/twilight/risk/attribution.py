"""收益归因。"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class AttributionResult:
    """收益归因结果。"""

    date: object
    total_return: float = 0.0
    factor_return: float = 0.0  # 因子收益贡献
    specific_return: float = 0.0  # 特异性收益
    factor_contributions: dict[str, float] = field(default_factory=dict)


def attribute_returns(
    weights: np.ndarray,
    exposures: np.ndarray,
    factor_returns: np.ndarray,
    specific_returns: np.ndarray,
    factor_names: list[str] | None = None,
) -> AttributionResult:
    """Brinson 风格收益归因。

    组合收益 = 因子收益 + 特异性收益
    因子收益 = w' * B * f
    特异性收益 = w' * epsilon

    Args:
        weights: 组合权重 (N,)
        exposures: 因子暴露矩阵 B (N x K)
        factor_returns: 因子收益率 f (K,)
        specific_returns: 特异性收益 epsilon (N,)
        factor_names: 因子名称列表
    """
    # 因子收益贡献
    factor_contrib = weights @ exposures * factor_returns  # (K,)
    total_factor_return = float(factor_contrib.sum())

    # 特异性收益
    total_specific_return = float(weights @ specific_returns)

    # 总收益
    total_return = total_factor_return + total_specific_return

    # 各因子贡献
    contributions = {}
    if factor_names:
        for i, name in enumerate(factor_names):
            contributions[name] = float(factor_contrib[i])

    return AttributionResult(
        date=None,
        total_return=total_return,
        factor_return=total_factor_return,
        specific_return=total_specific_return,
        factor_contributions=contributions,
    )
