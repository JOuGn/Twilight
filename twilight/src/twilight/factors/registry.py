"""因子注册表：从 config/factors.yaml 加载因子定义。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from twilight.core.logger import logger
from twilight.core.types import CalculationEngine, FactorMeta, Frequency


class FactorDefModel(BaseModel):
    """factors.yaml 单项定义。缺字段/类型错在这里定位到具体因子。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    expression: str = Field(min_length=1)
    frequency: Frequency = Frequency.DAILY
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    engine: CalculationEngine = CalculationEngine.POLARS

    def to_meta(self) -> FactorMeta:
        return FactorMeta(
            name=self.name,
            expression=self.expression,
            frequency=self.frequency,
            description=self.description,
            params=self.params,
            engine=self.engine,
        )


class FactorsFileModel(BaseModel):
    """factors.yaml 顶层结构。同名因子直接拒绝，不再静默后者覆盖前者。"""

    model_config = ConfigDict(extra="forbid")

    factors: list[FactorDefModel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _reject_duplicate_names(self) -> FactorsFileModel:
        seen: set[str] = set()
        duplicates: list[str] = []
        for item in self.factors:
            if item.name in seen and item.name not in duplicates:
                duplicates.append(item.name)
            seen.add(item.name)
        if duplicates:
            raise ValueError(f"因子名重复: {sorted(duplicates)}")
        return self


class FactorRegistry:
    """因子注册表。

    管理所有已注册因子的元数据，支持按名称/类别查询。
    """

    def __init__(self) -> None:
        self._factors: dict[str, FactorMeta] = {}

    def load_from_yaml(self, path: Path) -> None:
        """从 YAML 文件加载因子定义。"""
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        for item in FactorsFileModel.model_validate(data).factors:
            meta = item.to_meta()
            self._factors[meta.name] = meta

        logger.info(f"因子注册表加载完成: {len(self._factors)} 个因子")

    def register(self, meta: FactorMeta) -> None:
        """手动注册因子。"""
        self._factors[meta.name] = meta

    def get(self, name: str) -> FactorMeta:
        """按名称获取因子。"""
        if name not in self._factors:
            raise KeyError(f"因子未注册: {name}")
        return self._factors[name]

    def get_many(self, names: list[str]) -> list[FactorMeta]:
        """批量获取因子。"""
        return [self.get(n) for n in names]

    def list_all(self) -> list[FactorMeta]:
        """列出所有因子。"""
        return list(self._factors.values())

    def list_names(self) -> list[str]:
        """列出所有因子名称。"""
        return list(self._factors.keys())

    def __len__(self) -> int:
        return len(self._factors)

    def __contains__(self, name: str) -> bool:
        return name in self._factors


# 全局单例
_registry: FactorRegistry | None = None


def get_registry() -> FactorRegistry:
    """获取全局因子注册表。"""
    global _registry
    if _registry is None:
        _registry = FactorRegistry()
        from twilight.config import CONFIG_DIR

        factors_path = CONFIG_DIR / "factors.yaml"
        if factors_path.exists():
            _registry.load_from_yaml(factors_path)
    return _registry
