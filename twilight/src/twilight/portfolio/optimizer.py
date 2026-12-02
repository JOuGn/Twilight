"""组合优化（PyPortfolioOpt 封装）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from twilight.core.logger import logger


def _str_weights(weights: dict) -> dict[str, float]:
    """把优化器返回的权重落成 {symbol: 权重}。"""
    return {str(name): float(value) for name, value in weights.items()}


class PortfolioOptimizer:
    """组合优化器：封装 PyPortfolioOpt。

    支持方法：
    - 均值-方差（最大夏普）
    - 风险平价
    - 等权
    - 因子得分加权
    """

    def __init__(
        self,
        expected_returns: np.ndarray,
        cov_matrix: np.ndarray,
        asset_names: list[str] | None = None,
    ) -> None:
        """
        Args:
            expected_returns: 预期收益率向量 (N,)
            cov_matrix: 协方差矩阵 (N, N)
            asset_names: 资产名称列表
        """
        self.expected_returns = expected_returns
        self.cov_matrix = cov_matrix
        self.n_assets = len(expected_returns)
        self.asset_names = asset_names or [f"asset_{i}" for i in range(self.n_assets)]

    def max_sharpe(self, risk_free_rate: float = 0.0) -> dict[str, float]:
        """最大化夏普比率。"""
        from pypfopt import EfficientFrontier

        mu = pd.Series(self.expected_returns, index=self.asset_names)
        S = pd.DataFrame(self.cov_matrix, index=self.asset_names, columns=self.asset_names)

        ef = EfficientFrontier(mu, S)
        ef.max_sharpe(risk_free_rate=risk_free_rate)
        weights = ef.clean_weights()
        logger.info(
            f"组合优化(max_sharpe): {sum(1 for w in weights.values() if w > 0.001)} 只有效持仓"
        )
        return _str_weights(weights)

    def min_volatility(self) -> dict[str, float]:
        """最小化波动率。"""
        from pypfopt import EfficientFrontier

        mu = pd.Series(self.expected_returns, index=self.asset_names)
        S = pd.DataFrame(self.cov_matrix, index=self.asset_names, columns=self.asset_names)

        ef = EfficientFrontier(mu, S)
        ef.min_volatility()
        weights = ef.clean_weights()
        return _str_weights(weights)

    def risk_parity(self, asset_returns: pd.DataFrame) -> dict[str, float]:
        """风险平价（HRP）。

        必须给真实收益历史面板（列 = symbol，行 = 时间）。从 (mu, cov) 抽样凑收益
        会让权重既不可复现也没有统计意义，因此这里不接受隐式生成。
        """
        from pypfopt import HRPOpt

        missing = set(self.asset_names) - set(asset_returns.columns)
        if missing:
            raise ValueError(f"收益面板缺少列: {sorted(missing)}")

        hrp = HRPOpt(asset_returns[list(self.asset_names)])
        hrp.optimize()
        return _str_weights(hrp.clean_weights())

    def equal_weight(self) -> dict[str, float]:
        """等权。"""
        w = 1.0 / self.n_assets
        return {name: w for name in self.asset_names}

    def score_weight(self, scores: np.ndarray) -> dict[str, float]:
        """因子得分加权（得分越高权重越大）。

        Args:
            scores: 因子得分向量 (N,)，正值
        """
        # 归一化为权重
        scores = np.maximum(scores, 0)  # 负分置零
        total = scores.sum()
        if total == 0:
            return self.equal_weight()
        weights = scores / total
        return {name: float(w) for name, w in zip(self.asset_names, weights)}
