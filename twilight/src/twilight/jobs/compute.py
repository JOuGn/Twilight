"""PG canonical bars -> Polars factors -> PG factor values."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import polars as pl

from twilight.core.logger import logger
from twilight.core.types import CalculationEngine
from twilight.data.contracts_factor import FactorValue
from twilight.data.pg.repository import PgRepository
from twilight.factors.polars_core import compute_polars_factors, is_polars_supported
from twilight.factors.registry import FactorRegistry


@dataclass(frozen=True, slots=True)
class FactorJobReport:
    symbols: int
    rows_read: int
    rows_written: int
    null_values: int
    factor_names: tuple[str, ...]
    engine: str

    def summary(self) -> str:
        return (
            f"引擎 {self.engine}，标的 {self.symbols}，读取 {self.rows_read} 行，"
            f"写入 {self.rows_written} 个因子值，NULL {self.null_values} 个"
        )


class PgFactorJob:
    """Compute registered factors in bounded symbol batches without local files."""

    def __init__(
        self,
        repository: PgRepository,
        registry: FactorRegistry,
        *,
        batch_size: int = 50,
        warmup_days: int = 2200,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size 必须为正数")
        if warmup_days < 0:
            raise ValueError("warmup_days 不能为负数")
        self._repository = repository
        self._registry = registry
        self._batch_size = batch_size
        self._warmup_days = warmup_days
        self._now = now

    def run(
        self,
        symbols: Sequence[str],
        factor_names: Sequence[str],
        start_date: date,
        end_date: date,
        *,
        price_type: str = "raw",
        factor_version: str = "v1",
        derive: bool = True,
    ) -> FactorJobReport:
        if end_date < start_date:
            raise ValueError("结束日期不能早于起始日期")
        if not symbols or not factor_names:
            raise ValueError("标的和因子不能为空")
        if not factor_version:
            raise ValueError("factor_version 不能为空")
        selected = [name.upper() for name in dict.fromkeys(factor_names)]
        metas = self._registry.get_many(selected)
        unsupported = [
            meta.name
            for meta in metas
            if meta.engine is not CalculationEngine.POLARS
            or not is_polars_supported(meta.name)
        ]
        if unsupported:
            raise ValueError(f"PG 生产因子作业仅支持 Polars 因子: {unsupported}")

        derived = derive and {"VOL_YZ_20", "VOL_YZ_60"} <= set(selected)
        computed_at = self._now()
        if computed_at.tzinfo is None:
            raise ValueError("now() 必须返回带时区时间")

        rows_read, written, nulls = self._run_polars(
            self._fetch_batches(symbols, start_date, end_date, price_type),
            selected,
            start_date,
            factor_version,
            derived,
            computed_at,
        )
        output_names = list(selected)
        if derived:
            output_names += [
                "VOL_YZ_60_20_RATIO",
                "VOL_YZ_20_CHANGE_5D",
                "VOL_YZ_20_CHANGE_20D",
                "VOL_YZ_20_PCT_5Y",
            ]
        return FactorJobReport(
            symbols=len(symbols),
            rows_read=rows_read,
            rows_written=written,
            null_values=nulls,
            factor_names=tuple(output_names),
            engine="polars",
        )

    def _fetch_batches(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
        price_type: str,
    ):
        history_start = start_date - timedelta(days=self._warmup_days)
        for offset in range(0, len(symbols), self._batch_size):
            batch = list(symbols[offset : offset + self._batch_size])
            yield offset, batch, self._repository.fetch_equity_history(
                batch,
                start_date=history_start,
                end_date=end_date,
                price_type=price_type,
            )

    def _run_polars(
        self,
        batches,
        factor_names: Sequence[str],
        start_date: date,
        factor_version: str,
        derive: bool,
        computed_at: datetime,
    ) -> tuple[int, int, int]:
        rows_read = total_written = total_nulls = 0
        value_columns = [name.lower() for name in factor_names]
        if derive:
            value_columns += [
                "vol_yz_60_20_ratio",
                "vol_yz_20_change_5d",
                "vol_yz_20_change_20d",
                "vol_yz_20_pct_5y",
            ]
        for offset, batch, rows in batches:
            rows_read += len(rows)
            if not rows:
                continue
            frame = pl.DataFrame(rows).with_columns(
                pl.col("trade_date").cast(pl.Date),
                pl.col("source_time").cast(pl.Datetime("us", UTC)),
                pl.col("available_at").cast(pl.Datetime("us", UTC)),
            )
            wide = compute_polars_factors(
                frame, factor_names, derive=derive
            )
            metadata = frame.group_by("symbol").agg(
                pl.col("exchange").first().alias("exchange"),
                pl.col("market").first().alias("market"),
                pl.col("source_time").max().alias("source_time"),
                pl.col("available_at").max().alias("available_at"),
            )
            long = (
                wide.filter(pl.col("trade_date") >= start_date)
                .unpivot(
                    index=["symbol", "trade_date"],
                    on=value_columns,
                    variable_name="factor_name",
                    value_name="value",
                )
                .join(metadata, on="symbol", how="inner")
                .with_columns(
                    pl.when(pl.col("value").is_finite())
                    .then(pl.col("value"))
                    .otherwise(None)
                    .alias("value"),
                    pl.max_horizontal("source_time", "available_at", pl.lit(computed_at)).alias(
                        "factor_available_at"
                    ),
                )
            )
            total_nulls += int(long["value"].null_count())
            values = [
                FactorValue(
                    factor_name=row["factor_name"].upper(),
                    factor_version=factor_version,
                    market=row["market"],
                    exchange=row["exchange"],
                    symbol=row["symbol"],
                    trade_date=row["trade_date"],
                    value=row["value"],
                    source="polars_pg",
                    source_time=row["source_time"],
                    available_at=row["factor_available_at"],
                )
                for row in long.iter_rows(named=True)
            ]
            total_written += self._repository.bulk_upsert_factor_values(values)
            logger.info(
                f"Polars 因子批次 {offset // self._batch_size + 1}: "
                f"{len(batch)} 只，累计写入 {total_written}"
            )
        return rows_read, total_written, total_nulls
