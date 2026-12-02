"""PortfolioOptimizer 的权重键必须是 symbol 字符串。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from twilight.portfolio.optimizer import PortfolioOptimizer

MU = np.array([0.10, 0.05])
COV = np.array([[0.04, 0.006], [0.006, 0.01]])
NAMES = ["SH600000", "SZ000001"]


def _optimizer() -> PortfolioOptimizer:
    return PortfolioOptimizer(MU, COV, asset_names=NAMES)


@pytest.mark.parametrize("method", ["max_sharpe", "min_volatility", "equal_weight"])
def test_weights_keyed_by_symbol_and_sum_to_one(method: str) -> None:
    weights = getattr(_optimizer(), method)()

    assert set(weights) == set(NAMES)
    assert all(isinstance(k, str) and isinstance(v, float) for k, v in weights.items())
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-6)


def test_risk_parity_is_deterministic_and_keyed_by_symbol() -> None:
    """回归测试：旧实现每次用 np.random 抽收益，同输入两次结果不同。"""
    returns = pd.DataFrame(
        {
            "SH600000": [0.01, -0.02, 0.03, 0.00, -0.01] * 10,
            "SZ000001": [0.02, 0.01, -0.03, 0.01, 0.00] * 10,
        }
    )
    optimizer = _optimizer()

    first = optimizer.risk_parity(returns)
    second = optimizer.risk_parity(returns)

    assert first == second
    assert set(first) <= set(NAMES)
    assert all(isinstance(k, str) and isinstance(v, float) for k, v in first.items())
    assert sum(first.values()) == pytest.approx(1.0, abs=1e-4)


def test_risk_parity_rejects_returns_panel_missing_columns() -> None:
    returns = pd.DataFrame({"SH600000": [0.01, 0.02, -0.01, 0.00, 0.03] * 5})

    with pytest.raises(ValueError, match="缺少列"):
        _optimizer().risk_parity(returns)
