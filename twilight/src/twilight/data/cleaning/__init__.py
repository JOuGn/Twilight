"""数据清洗流水线。

清洗顺序：去重 → 缺失值 → 异常值 → 复权调整 → 股票池过滤
质量检查未通过则阻断下游计算。
"""

from __future__ import annotations

import polars as pl

from twilight.core.logger import logger
from twilight.data.cleaning.duplicates import remove_duplicates
from twilight.data.cleaning.filters import filter_stock_pool
from twilight.data.cleaning.missing import fill_missing, report_missing
from twilight.data.cleaning.outliers import detect_limit_moves, detect_price_jumps
from twilight.data.quality import run_quality_gate


class CleaningPipeline:
    """数据清洗流水线。

    用法:
        pipeline = CleaningPipeline()
        clean_df = pipeline.run(raw_df)
    """

    def __init__(
        self,
        exclude_st: bool = True,
        exclude_new_days: int = 60,
        jump_threshold: float = 0.2,
        quality_strict: bool = True,
    ) -> None:
        self.exclude_st = exclude_st
        self.exclude_new_days = exclude_new_days
        self.jump_threshold = jump_threshold
        self.quality_strict = quality_strict

    def run(self, df: pl.DataFrame) -> pl.DataFrame:
        """执行完整清洗流水线。

        Args:
            df: 原始行情数据 [symbol, date, open, high, low, close, volume, ...]

        Returns:
            清洗后的数据

        Raises:
            QualityGateError: 入口门禁未通过，不进入任何清洗步骤
        """
        # 入口即门禁：外部数据第一次进管道，此处挡住后下游不再重复判
        run_quality_gate(df, strict=self.quality_strict)

        initial_rows = df.height
        logger.info(f"清洗开始: {initial_rows} 行")

        # 1. 去重
        df = remove_duplicates(df)

        # 2. 缺失值处理
        missing_report = report_missing(df)
        if missing_report["total_missing_rate"] > 0.3:
            logger.warning(f"缺失率过高: {missing_report['total_missing_rate']:.1%}")
        df = fill_missing(df)

        # 3. 异常值标记（不删除，标记供下游使用）
        df = detect_limit_moves(df)
        df = detect_price_jumps(df, threshold=self.jump_threshold)

        # 4. 股票池过滤
        df = filter_stock_pool(
            df,
            exclude_st=self.exclude_st,
            exclude_new_days=self.exclude_new_days,
        )

        final_rows = df.height
        logger.info(
            f"清洗完成: {initial_rows} → {final_rows} 行 (移除 {initial_rows - final_rows})"
        )
        return df
