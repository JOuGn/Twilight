"""交易成本模型（券商差异化）。"""

from __future__ import annotations

from twilight.core.types import CostConfig


def compute_transaction_cost(
    trade_amount: float,
    direction: str,
    config: CostConfig,
) -> float:
    """计算单笔交易成本。

    Args:
        trade_amount: 成交金额（正数）
        direction: "buy" 或 "sell"
        config: 券商成本配置

    Returns:
        总成本（元）
    """
    # 佣金（双向，有最低限额）
    commission = max(trade_amount * config.commission_rate, config.commission_min)

    # 印花税（仅卖出）
    stamp_tax = trade_amount * config.stamp_tax_rate if direction == "sell" else 0.0

    # 过户费（双向）
    transfer_fee = trade_amount * config.transfer_fee_rate

    # 滑点（双向）
    slippage = trade_amount * config.slippage_rate

    return commission + stamp_tax + transfer_fee + slippage


def compute_portfolio_cost(
    turnover: float,
    portfolio_value: float,
    config: CostConfig,
) -> float:
    """计算组合调仓成本。

    Args:
        turnover: 换手率（0~1，单边）
        portfolio_value: 组合总市值
        config: 券商成本配置

    Returns:
        总调仓成本（元）
    """
    trade_value = turnover * portfolio_value
    # 买入和卖出各一半
    buy_cost = compute_transaction_cost(trade_value / 2, "buy", config)
    sell_cost = compute_transaction_cost(trade_value / 2, "sell", config)
    return buy_cost + sell_cost


def get_cost_config(broker_name: str = "东方财富") -> CostConfig:
    """获取券商成本配置。"""
    from twilight.config import get_settings

    settings = get_settings()
    for broker in settings.brokers:
        if broker.name == broker_name:
            return CostConfig(
                broker=broker.name,
                commission_rate=broker.commission_rate,
                commission_min=broker.commission_min,
                stamp_tax_rate=broker.stamp_tax_rate,
                transfer_fee_rate=broker.transfer_fee_rate,
                slippage_rate=broker.slippage_rate,
            )

    # 默认配置
    return CostConfig(broker=broker_name)
