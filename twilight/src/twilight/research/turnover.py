"""因子换手率分析。"""

from __future__ import annotations

import numpy as np
import polars as pl

from twilight.core.logger import logger


def compute_factor_turnover(
    factor_df: pl.DataFrame,
    factor_col: str,
    top_pct: float = 0.2,
) -> float:
    """计算因子分组换手率。

    每期 Top N% 组的成员变化比例。

    Args:
        factor_df: [symbol, date, {factor_col}]
        factor_col: 因子列名
        top_pct: Top 组比例（默认 20%）

    Returns:
        平均换手率
    """
    dates = factor_df["date"].unique().sort().to_list()
    turnovers: list[float] = []
    prev_top: set[str] = set()

    for dt in dates:
        cs = factor_df.filter(pl.col("date") == dt).sort(factor_col, descending=True)
        n_top = max(1, int(cs.height * top_pct))
        current_top = set(cs["symbol"].head(n_top).to_list())

        if prev_top:
            changed = len(current_top - prev_top)
            turnover = changed / n_top if n_top > 0 else 0.0
            turnovers.append(turnover)

        prev_top = current_top

    avg_turnover = float(np.mean(turnovers)) if turnovers else 0.0
    logger.debug(f"因子换手率 [{factor_col}]: {avg_turnover:.2%}")
    return avg_turnover
