"""core 模块公共接口。"""

from twilight.core.logger import logger, setup_file_logging
from twilight.core.storage import Storage
from twilight.core.types import (
    BacktestResult,
    BarraSnapshot,
    CostConfig,
    FactorExposure,
    FactorMeta,
    Frequency,
    ModelMeta,
    Signal,
    SignalBatch,
    SignalDirection,
    Stage,
)

__all__ = [
    "BacktestResult",
    "BarraSnapshot",
    "CostConfig",
    "FactorExposure",
    "FactorMeta",
    "Frequency",
    "ModelMeta",
    "Signal",
    "SignalBatch",
    "SignalDirection",
    "Stage",
    "Storage",
    "logger",
    "setup_file_logging",
]
