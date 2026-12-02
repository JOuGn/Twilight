"""组合收益归因（Brinson）。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BrinsonAttribution:
    """Brinson 归因结果。"""

    total_return: float = 0.0
    allocation_effect: float = 0.0  # 配置效应
    selection_effect: float = 0.0  # 选股效应
    interaction_effect: float = 0.0  # 交互效应
    sector_attribution: dict[str, dict[str, float]] = field(default_factory=dict)


def brinson_attribution(
    portfolio_weights: dict[str, float],
    benchmark_weights: dict[str, float],
    portfolio_returns: dict[str, float],
    benchmark_returns: dict[str, float],
    sector_map: dict[str, str] | None = None,
) -> BrinsonAttribution:
    """Brinson 单期归因。

    配置效应：行业配置偏离 × 基准行业收益
    选股效应：基准行业权重 × 个股超额收益
    交互效应：配置偏离 × 超额收益

    Args:
        portfolio_weights: 组合权重 {symbol: weight}
        benchmark_weights: 基准权重 {symbol: weight}
        portfolio_returns: 组合个股收益 {symbol: return}
        benchmark_returns: 基准个股收益 {symbol: return}
        sector_map: 股票→行业映射 {symbol: sector}
    """
    if not sector_map:
        # 无行业信息时，简化为总体归因
        total_p = sum(
            portfolio_weights.get(s, 0) * portfolio_returns.get(s, 0) for s in portfolio_weights
        )
        total_b = sum(
            benchmark_weights.get(s, 0) * benchmark_returns.get(s, 0) for s in benchmark_weights
        )

        return BrinsonAttribution(
            total_return=total_p,
            selection_effect=total_p - total_b,
        )

    # 按行业聚合
    sectors = set(sector_map.values())
    allocation = 0.0
    selection = 0.0
    interaction = 0.0
    sector_attr = {}

    for sector in sectors:
        stocks = [s for s, sec in sector_map.items() if sec == sector]

        # 行业权重
        wp = sum(portfolio_weights.get(s, 0) for s in stocks)
        wb = sum(benchmark_weights.get(s, 0) for s in stocks)

        # 行业收益
        rp = (
            (sum(portfolio_weights.get(s, 0) * portfolio_returns.get(s, 0) for s in stocks) / wp)
            if wp > 0
            else 0
        )
        rb = (
            (sum(benchmark_weights.get(s, 0) * benchmark_returns.get(s, 0) for s in stocks) / wb)
            if wb > 0
            else 0
        )

        # 总基准收益
        rb_total = sum(
            benchmark_weights.get(s, 0) * benchmark_returns.get(s, 0) for s in benchmark_weights
        )

        alloc = (wp - wb) * (rb - rb_total)
        select = wb * (rp - rb)
        inter = (wp - wb) * (rp - rb)

        allocation += alloc
        selection += select
        interaction += inter
        sector_attr[sector] = {"allocation": alloc, "selection": select, "interaction": inter}

    total = allocation + selection + interaction

    return BrinsonAttribution(
        total_return=total,
        allocation_effect=allocation,
        selection_effect=selection,
        interaction_effect=interaction,
        sector_attribution=sector_attr,
    )
