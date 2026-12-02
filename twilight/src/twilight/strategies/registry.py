"""策略注册表。"""

from __future__ import annotations

from twilight.core.logger import logger
from twilight.strategies.base import BaseStrategy


class StrategyRegistry:
    """策略注册表：管理所有已注册策略。"""

    def __init__(self) -> None:
        self._strategies: dict[str, type[BaseStrategy]] = {}

    def register(self, name: str, strategy_cls: type[BaseStrategy]) -> None:
        """注册策略类。"""
        self._strategies[name] = strategy_cls
        logger.debug(f"策略注册: {name}")

    def get(self, name: str) -> type[BaseStrategy]:
        """获取策略类。"""
        if name not in self._strategies:
            raise KeyError(f"策略未注册: {name}. 可用: {list(self._strategies.keys())}")
        return self._strategies[name]

    def list_all(self) -> list[str]:
        """列出所有已注册策略。"""
        return list(self._strategies.keys())

    def __contains__(self, name: str) -> bool:
        return name in self._strategies


# 全局单例
_registry = StrategyRegistry()


def get_strategy_registry() -> StrategyRegistry:
    """获取全局策略注册表。"""
    return _registry


def register_builtin_strategies() -> None:
    """注册内置策略。"""
    from twilight.strategies.multi_factor.production import MultiFactorProduction
    from twilight.strategies.multi_factor.research import MultiFactorResearch

    _registry.register("multi_factor_research", MultiFactorResearch)
    _registry.register("multi_factor_production", MultiFactorProduction)
