"""结构化协方差矩阵（numpy）。

Σ = B·F·B' + D
B: 因子暴露矩阵 (N x K)
F: 因子协方差矩阵 (K x K)
D: 特异性风险对角矩阵 (N x N)
"""

from __future__ import annotations

import numpy as np

from twilight.core.logger import logger


def compute_factor_covariance(
    factor_returns: np.ndarray,
    half_life: int = 90,
) -> np.ndarray:
    """计算因子协方差矩阵（指数加权）。

    Args:
        factor_returns: 因子收益率矩阵 (T x K)
        half_life: 半衰期（天）

    Returns:
        因子协方差矩阵 (K x K)
    """
    T, K = factor_returns.shape

    # 指数衰减权重
    decay = np.log(2) / half_life
    weights = np.exp(-decay * np.arange(T)[::-1])
    weights /= weights.sum()

    # 加权协方差
    mean = np.average(factor_returns, axis=0, weights=weights)
    centered = factor_returns - mean
    cov = np.zeros((K, K))
    for t in range(T):
        cov += weights[t] * np.outer(centered[t], centered[t])

    # 年化
    cov *= 252
    return cov


def compute_specific_risk(
    residuals: np.ndarray,
    half_life: int = 90,
) -> np.ndarray:
    """计算特异性风险（残差方差，指数加权）。

    Args:
        residuals: 回归残差矩阵 (T x N)
        half_life: 半衰期

    Returns:
        特异性风险向量 (N,)，年化标准差
    """
    T, N = residuals.shape
    decay = np.log(2) / half_life
    weights = np.exp(-decay * np.arange(T)[::-1])
    weights /= weights.sum()

    var = np.average(residuals**2, axis=0, weights=weights)
    return np.sqrt(var * 252)


def structured_covariance(
    exposure_matrix: np.ndarray,
    factor_cov: np.ndarray,
    specific_risk: np.ndarray,
) -> np.ndarray:
    """构建结构化协方差矩阵。

    Σ = B·F·B' + D

    Args:
        exposure_matrix: 因子暴露 B (N x K)
        factor_cov: 因子协方差 F (K x K)
        specific_risk: 特异性风险 (N,)

    Returns:
        总协方差矩阵 (N x N)
    """
    N = exposure_matrix.shape[0]
    D = np.diag(specific_risk**2)
    sigma = exposure_matrix @ factor_cov @ exposure_matrix.T + D
    logger.debug(f"结构化协方差矩阵: {N}x{N}")
    return sigma
