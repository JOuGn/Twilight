"""研究阶段：模型训练（因子筛选 + 组合优化）。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from twilight.core.logger import logger
from twilight.core.types import Frequency, ModelMeta
from twilight.models.base import BaseModel


class MultiFactorModel(BaseModel):
    """多因子打分模型。

    固化产物 = 因子列表 + 因子权重 + 频率。
    训练过程：确定哪些因子入选、各因子权重。
    """

    def __init__(self, meta: ModelMeta | None = None) -> None:
        super().__init__(meta)
        self.factor_names: list[str] = []
        self.factor_weights: dict[str, float] = {}
        self.frequency = Frequency.DAILY

    def train(self, data: pl.DataFrame, **kwargs: Any) -> dict[str, Any]:
        """训练：确定因子组合和权重。

        Args:
            data: 因子面板数据 [symbol, date, factor_1, factor_2, ..., forward_return]
            kwargs:
                factor_cols: 候选因子列名
                method: 权重方法 ("ic_weighted", "equal", "optimized")

        Returns:
            训练指标
        """
        factor_cols = kwargs.get("factor_cols", [])
        method = kwargs.get("method", "ic_weighted")

        if not factor_cols:
            factor_cols = [c for c in data.columns if c not in ("symbol", "date", "forward_return")]
        if not factor_cols:
            raise ValueError("训练数据没有可用因子列（除 symbol/date/forward_return 外）")

        logger.info(f"[训练] 候选因子: {factor_cols}, 方法: {method}")

        if method == "equal":
            w = 1.0 / len(factor_cols)
            self.factor_weights = {c: w for c in factor_cols}
        elif method == "ic_weighted":
            # 用 IC 绝对值作为权重
            from twilight.research.ic_analysis import compute_ic

            return_df = data.select(["symbol", "date", "forward_return"])
            weights = {}
            for col in factor_cols:
                factor_df = data.select(["symbol", "date", col])
                ic_result = compute_ic(factor_df, return_df, col)
                weights[col] = abs(ic_result.ic_mean)

            total = sum(weights.values())
            self.factor_weights = (
                {k: v / total for k, v in weights.items()}
                if total > 0
                else {c: 1.0 / len(factor_cols) for c in factor_cols}
            )
        else:
            w = 1.0 / len(factor_cols)
            self.factor_weights = {c: w for c in factor_cols}

        self.factor_names = factor_cols
        self._trained = True

        metrics = {
            "n_factors": len(factor_cols),
            "method": method,
            "weights": self.factor_weights,
        }
        logger.info(f"[训练] 完成: {metrics}")
        return metrics

    def predict(self, data: pl.DataFrame) -> pl.DataFrame:
        """预测：加权打分。

        Args:
            data: [symbol, date, factor_1, factor_2, ...]

        Returns:
            [symbol, date, score]
        """
        if not self._trained:
            raise RuntimeError("模型未训练/未加载，不能预测")

        # 标准化后加权
        df = data.select(["symbol", "date"] + self.factor_names)

        # Z-Score 标准化（按日期截面）
        for col in self.factor_names:
            df = df.with_columns(
                [
                    (
                        (pl.col(col) - pl.col(col).mean().over("date"))
                        / pl.col(col).std().over("date")
                    ).alias(col)
                ]
            )

        # 加权求和
        if not self.factor_weights:
            raise ValueError("factor_weights 为空，无法合成打分")
        score_expr = pl.lit(0.0)
        for col, weight in self.factor_weights.items():
            score_expr = score_expr + pl.col(col) * weight
        df = df.with_columns(score_expr.alias("score"))

        return df.select(["symbol", "date", "score"])

    def _save_impl(self, path: Path) -> None:
        """保存模型为 YAML。"""
        model_data = {
            "factor_names": self.factor_names,
            "factor_weights": self.factor_weights,
            "frequency": self.frequency.value,
            "meta": {
                "model_id": self.meta.model_id if self.meta else "unknown",
                "strategy": self.meta.strategy if self.meta else "multi_factor",
                "created_at": datetime.now().isoformat(),
            },
        }
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(model_data, f, allow_unicode=True, default_flow_style=False)

    def _load_impl(self, path: Path) -> None:
        """从 YAML 加载模型。"""
        with open(path, encoding="utf-8") as f:
            model_data = yaml.safe_load(f)

        self.factor_names = model_data["factor_names"]
        self.factor_weights = model_data["factor_weights"]
        self.frequency = Frequency(model_data.get("frequency", "daily"))
