"""生产阶段：加载模型 + 计算因子 + 输出预测。

生产阶段禁止训练，只允许 load() + predict()。
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from twilight.core.logger import logger
from twilight.models.train import MultiFactorModel


def load_and_predict(
    model_path: Path,
    factor_df: pl.DataFrame,
) -> pl.DataFrame:
    """加载固化模型并执行预测。

    这是生产阶段的唯一入口。

    Args:
        model_path: 模型文件路径（YAML）
        factor_df: 当日因子数据 [symbol, date, factor_1, ...]

    Returns:
        [symbol, date, score]
    """
    model = MultiFactorModel()
    model.load(model_path)

    logger.info(f"[生产预测] 模型加载: {model_path.name}, 因子: {model.factor_names}")

    scores = model.predict(factor_df)
    logger.info(f"[生产预测] 输出: {scores.height} 只股票")
    return scores
