"""数据获取封装。

统一数据访问接口，底层使用 Qlib DataHandler。
研究和生产共享同一数据源。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

from twilight.core.logger import logger
from twilight.core.types import Frequency


class DataProvider:
    """数据提供者：封装 Qlib 数据访问。

    所有模块通过此接口获取行情数据，确保研究/生产数据一致。
    """

    def __init__(self, frequency: Frequency = Frequency.DAILY) -> None:
        self.frequency = frequency

    def get_price(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
        fields: Sequence[str] | None = None,
    ) -> pl.DataFrame:
        """获取行情数据。

        Args:
            symbols: 股票代码列表（如 ["SH600000", "SZ000001"]）
            start_date: 起始日期
            end_date: 结束日期
            fields: 字段列表，默认 OHLCV

        Returns:
            Polars DataFrame: [symbol, date, open, high, low, close, volume, amount]
        """
        from qlib.data import D

        if fields is None:
            fields = ["$open", "$high", "$low", "$close", "$volume", "$factor"]

        df = D.features(
            instruments=list(symbols),
            fields=list(fields),
            start_time=start_date.isoformat(),
            end_time=end_date.isoformat(),
            freq="day" if self.frequency == Frequency.DAILY else "1min",
        )

        # Qlib returns pandas, so the conversion is deliberately made at this
        # boundary. Normalize the MultiIndex to a deterministic Polars frame.
        reset = df.reset_index()
        result = pl.from_pandas(reset)
        result = result.rename(
            {"instrument": "symbol", "datetime": "date"}
            | {c: c.removeprefix("$") for c in result.columns if c.startswith("$")}
        )
        # Qlib 给的是 datetime[μs]，项目里 date 列统一成 pl.Date 才能和 raw 分区拼接
        result = result.with_columns(pl.col("date").cast(pl.Date, strict=True))
        duplicate_keys = (
            result.group_by(["symbol", "date"])
            .len()
            .filter(pl.col("len") > 1)
            .height
        )
        if duplicate_keys:
            raise ValueError(f"Qlib 返回 {duplicate_keys} 个重复的 (symbol, date) 主键")
        result = result.sort(["symbol", "date"])
        logger.debug(f"获取行情: {len(symbols)} 只, {start_date} ~ {end_date}, {result.height} 行")
        return result

    def get_instruments(self, pool: str = "csi300") -> list[str]:
        """获取股票池成分股。

        Args:
            pool: 股票池名称（csi300/csi500/csi800/all）
        """
        from qlib.data import D

        instruments = D.instruments(market=pool)
        stock_list = D.list_instruments(instruments=instruments, as_list=True)
        logger.debug(f"股票池 {pool}: {len(stock_list)} 只")
        return list(stock_list)

    def get_calendar(
        self,
        start_date: date,
        end_date: date,
    ) -> list[date]:
        """获取交易日历。"""
        from qlib.data import D

        cal = D.calendar(
            start_time=start_date.isoformat(),
            end_time=end_date.isoformat(),
            freq="day",
        )
        return [d.date() if hasattr(d, "date") else d for d in cal]

    def check_continuity(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
    ) -> pl.DataFrame:
        """检查数据连续性（按模型频率）。

        返回每只股票的缺失天数和缺失率。
        """
        calendar = self.get_calendar(start_date, end_date)
        expected_days = len(calendar)

        rows = []
        for symbol in symbols:
            df = self.get_price([symbol], start_date, end_date, fields=["$close"])
            actual_days = df.height
            missing = expected_days - actual_days
            rows.append({
                "symbol": symbol,
                "expected_days": expected_days,
                "actual_days": actual_days,
                "missing_days": missing,
                "missing_rate": missing / expected_days if expected_days > 0 else 0.0,
            })

        result = pl.DataFrame(rows)
        logger.info(
            f"连续性检查: {len(symbols)} 只, "
            f"缺失率>5%: {result.filter(pl.col('missing_rate') > 0.05).height} 只"
        )
        return result
