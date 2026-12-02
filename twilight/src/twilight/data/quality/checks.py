"""质量检查规则。"""

from __future__ import annotations

from typing import Any

import polars as pl


class QualityChecker:
    """数据质量检查器。

    检查项：
    - OHLC 逻辑一致性（high >= low, high >= open/close）
    - 成交量非负
    - 缺失率
    - 价格正值
    """

    def __init__(self, df: pl.DataFrame) -> None:
        self.df = df

    def run_all(self) -> list[dict[str, Any]]:
        """执行所有检查，返回结果列表。"""
        results = []
        results.append(self._check_ohlc_consistency())
        results.append(self._check_volume_non_negative())
        results.append(self._check_price_positive())
        results.append(self._check_missing_rate())
        return results

    def _check_ohlc_consistency(self) -> dict[str, Any]:
        """OHLC 逻辑：high >= max(open, close), low <= min(open, close)。

        停牌日（tradestatus=0）不参与：当天没有真实成交价，源端 O/H/L 是占位值。
        实测 SH600472 2007-12-26 源端返回 O=H=L=51.82、C=preclose=49.05，
        对这类行套用交叉约束只会持续误报，掩盖真正的交易日异常。
        """
        required = {"open", "high", "low", "close"}
        missing = required - set(self.df.columns)
        if missing:
            # 缺列即数据不符合 PriceFrame 契约，不能当作通过
            return {"name": "ohlc_consistency", "passed": False, "severity": "critical",
                    "message": f"缺少必需列: {sorted(missing)}"}

        scope = self.df
        suspended = 0
        if "tradestatus" in self.df.columns:
            trading = pl.col("tradestatus").fill_null(1) != 0
            suspended = self.df.filter(~trading).height
            scope = self.df.filter(trading)

        violations = scope.filter(
            (pl.col("high") < pl.col("low"))
            | (pl.col("high") < pl.col("open"))
            | (pl.col("high") < pl.col("close"))
            | (pl.col("low") > pl.col("open"))
            | (pl.col("low") > pl.col("close"))
        )

        count = violations.height
        passed = count == 0
        detail = f"OHLC逻辑异常: {count} 行" if not passed else "OHLC逻辑正常"
        if suspended:
            detail += f"（跳过停牌 {suspended} 行）"
        return {
            "name": "ohlc_consistency",
            "passed": passed,
            "severity": "critical" if not passed else "info",
            "message": detail,
            "count": count,
            "skipped_suspended": suspended,
        }

    def _check_volume_non_negative(self) -> dict[str, Any]:
        """成交量非负。"""
        if "volume" not in self.df.columns:
            return {"name": "volume_non_negative", "passed": False, "severity": "critical",
                    "message": "缺少必需列: ['volume']"}

        count = self.df.filter(pl.col("volume") < 0).height
        passed = count == 0
        return {
            "name": "volume_non_negative",
            "passed": passed,
            "severity": "critical" if not passed else "info",
            "message": f"成交量为负: {count} 行" if not passed else "成交量正常",
            "count": count,
        }

    def _check_price_positive(self) -> dict[str, Any]:
        """价格为正。"""
        if "close" not in self.df.columns:
            return {"name": "price_positive", "passed": False, "severity": "critical",
                    "message": "缺少必需列: ['close']"}

        count = self.df.filter(pl.col("close") <= 0).height
        passed = count == 0
        return {
            "name": "price_positive",
            "passed": passed,
            "severity": "critical" if not passed else "info",
            "message": f"价格非正: {count} 行" if not passed else "价格正常",
            "count": count,
        }

    def _check_missing_rate(self, threshold: float = 0.1) -> dict[str, Any]:
        """缺失率检查（阈值 10%）。"""
        total_cells = self.df.height * self.df.width
        if total_cells == 0:
            return {"name": "missing_rate", "passed": True, "severity": "info",
                    "message": "空数据"}

        null_counts = self.df.null_count()
        total_nulls = sum(null_counts.to_dicts()[0].values())
        rate = total_nulls / total_cells

        passed = rate <= threshold
        return {
            "name": "missing_rate",
            "passed": passed,
            "severity": "warning" if not passed else "info",
            "message": (
                f"缺失率 {rate:.1%} 超过阈值 {threshold:.0%}"
                if not passed
                else f"缺失率 {rate:.1%}"
            ),
            "rate": rate,
        }
