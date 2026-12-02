"""共享数据类型定义。

所有模块通过此文件引用公共类型，避免循环依赖。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

import polars as pl

# ─── 枚举 ────────────────────────────────────────────────────────────────────


class Frequency(StrEnum):
    """模型/数据频率。"""

    DAILY = "daily"
    MINUTE = "minute"


class CalculationEngine(StrEnum):
    """因子计算引擎；Polars 为默认优先实现。"""

    POLARS = "polars"
    QLIB = "qlib"


class Stage(StrEnum):
    """策略生命周期阶段。"""

    EXPLORATION = "exploration"
    VALIDATION = "validation"
    PRODUCTION = "production"


class SignalDirection(StrEnum):
    """信号方向。"""

    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


# ─── 核心数据类 ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FactorMeta:
    """因子元数据。"""

    name: str
    expression: str
    frequency: Frequency = Frequency.DAILY
    description: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    engine: CalculationEngine = CalculationEngine.POLARS


@dataclass(frozen=True)
class Signal:
    """单只股票的交易信号。"""

    symbol: str
    date: date
    score: float
    weight: float
    direction: SignalDirection = SignalDirection.LONG
    strategy: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SignalBatch:
    """一批信号（某日某策略的全部输出）。"""

    strategy: str
    date: date
    signals: list[Signal] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_polars(self) -> pl.DataFrame:
        """转换为 Polars DataFrame。"""
        rows = [
            {
                "symbol": s.symbol,
                "date": s.date,
                "score": s.score,
                "weight": s.weight,
                "direction": s.direction.value,
                "strategy": s.strategy,
            }
            for s in self.signals
        ]
        return pl.DataFrame(rows)


@dataclass(frozen=True)
class FactorExposure:
    """单只股票的因子暴露快照。"""

    symbol: str
    date: date
    exposures: dict[str, float] = field(default_factory=dict)


@dataclass
class BarraSnapshot:
    """某日的 Barra 风险模型快照。"""

    date: date
    factor_returns: dict[str, float] = field(default_factory=dict)
    factor_covariance: Any = None  # numpy ndarray
    specific_risk: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ModelMeta:
    """固化模型的元数据。"""

    model_id: str
    strategy: str
    stage: Stage
    frequency: Frequency
    factors: list[str]
    created_at: datetime
    description: str = ""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BacktestResult:
    """回测结果摘要。"""

    strategy: str
    start_date: date
    end_date: date
    total_return: float
    annual_return: float
    sharpe_ratio: float
    max_drawdown: float
    calmar_ratio: float
    turnover: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CostConfig:
    """交易成本配置（券商差异化）。"""

    broker: str
    commission_rate: float = 0.00025  # 万2.5
    commission_min: float = 5.0  # 最低5元
    stamp_tax_rate: float = 0.0005  # 印花税（卖出）
    transfer_fee_rate: float = 0.00001  # 过户费
    slippage_rate: float = 0.001  # 滑点估计


# ─── 类型别名 ────────────────────────────────────────────────────────────────

FactorFrame = pl.DataFrame  # columns: [symbol, date, factor_name, value]
PriceFrame = pl.DataFrame  # columns: [symbol, date, open, high, low, close, volume, amount]
WeightFrame = pl.DataFrame  # columns: [symbol, date, weight]
