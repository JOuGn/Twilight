"""日线统一层：多源 raw → canonical。

口径决定（2026-11-04 与用户确认）：**采集按各自口径分别落 raw，落盘统一发生在这一层**。
所以这里不是"把两个源混写进同一个 raw 分区"，而是两份 append-only 真源 + 一个可重建的
归并产物，符合数据层"按失败域分层、派生层可重建"的既有纪律：

```
daily_bars_raw          (baostock，沪深全历史，实测北交所 0 行)  ┐
daily_bars_ifind_raw    (iFinD，补 baostock 覆盖不到的票)        ┘→ daily_bars_canonical
```

优先级规则按交易所定，且必须有实测依据：

- **SH/SZ → baostock 主，iFinD 只补 baostock 缺的 (symbol,date)**。
  理由不是习惯而是量纲：iFinD 的 markdown 应答里成交量/额是**四舍五入后的显示值**
  （SZ000001 2026-09-30 实测 `1.0454亿` vs baostock raw `104535745`，相对误差 ~4e-5），
  价虽然一致，量额精度低于真源，没有理由让它覆盖已有行。
- **BJ → iFinD 唯一可用源**（baostock `query_stock_basic` 只有 sh/sz 前缀）。

另外两件事在这层显式承认，不留成隐式约定：

1. 行级溯源：canonical 多一列 ``_source``。分区 manifest 的 ``source`` 只能记一个值，
   混写场景下不够用，所以溯源落到行上。
2. iFinD 的日频应答里没有 ``tradestatus``/``is_st``，来自 iFinD 的行这两列是 null。
   下游若依赖停牌标记或 ST 过滤，必须先按 ``_source`` 分流，不能当两源同构。
3. 北交所代码切换（830799 → 920799）会让"同一只票"在两个源里是两个 symbol。
   归并前用 alias 表显式映射（见 ``load_aliases``），不猜、不按名称模糊匹配。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from twilight.core.logger import logger
from twilight.data.backfill import RAW_DATASET
from twilight.data.quality import run_quality_gate
from twilight.data.sources.base import BARS_COLUMNS
from twilight.data.sources.registry import default_priority
from twilight.data.store import PartitionStore

IFIND_RAW_DATASET = "daily_bars_ifind_raw"
WIND_RAW_DATASET = "daily_bars_wind_raw"
CANONICAL_DATASET = "daily_bars_canonical"
JOIN_KEYS = ["symbol", "date"]
SOURCE_COLUMN = "_source"
SOURCES_COLUMN = "_sources"
CANONICAL_COLUMNS = [*BARS_COLUMNS, SOURCE_COLUMN, SOURCES_COLUMN]

# 口径决定（2026-11-04 与用户确认）：**默认 Wind 与 iFinD 可靠**，所以价格量额先取它们的值，
# baostock 退到兜底位。这一条反转了上一版的规则（当时按实测"baostock 量额精度更高"把
# 它排在前面），反转的代价与补偿如下：
#   - 代价：沪深行的 volume/amount 会变成 Wind/iFinD 的四舍五入显示值（实测相对偏差 ~3e-5）。
#   - 补偿：合并粒度同时从"整行择一源"改成**字段级补齐**，所以 baostock 独有的
#     tradestatus / is_st 仍然会被取用，不会因为没有整行选它而丢失 —— 下游 ST 过滤
#     与停牌判定不受这次反转影响。
# Wind 目前只在登记表里占位（available=False：本会话内没有任何已证实的个股历史行情工具），
# 所以它不会出现在这个顺序里；等分叉探针通过、能力与额度在登记表里被转成可用，
# default_priority() 会自动把它顶到首位，归并层一行都不用改。
DEFAULT_PRIORITY: dict[str, list[str]] = default_priority()
_NO_RANK = 1_000_000


@dataclass
class UnifyReport:
    """归并结果。每个数字都能回到具体规则，便于事后复盘"为什么这行是这个源"。"""

    start_year: int | None = None
    end_year: int | None = None
    rows_by_partition: dict[str, int] = field(default_factory=dict)
    rows_by_source: dict[str, int] = field(default_factory=dict)
    overlap_rows: int = 0
    ifind_only_rows: int = 0
    baostock_only_rows: int = 0
    remapped: int = 0
    unresolved_alias: list[str] = field(default_factory=list)
    skipped_reason: str | None = None

    @property
    def total(self) -> int:
        return sum(self.rows_by_partition.values())

    def summary(self) -> str:
        return (
            f"canonical {self.total} 行（分区 {self.rows_by_partition}），"
            f"按源 {self.rows_by_source}；两源重叠 {self.overlap_rows}，"
            f"仅 iFinD {self.ifind_only_rows}，仅 baostock {self.baostock_only_rows}，"
            f"代码映射 {self.remapped} 行"
            + (f"，未登记 alias {len(self.unresolved_alias)} 只" if self.unresolved_alias else "")
        )


def load_aliases(path: Path | None) -> dict[str, str]:
    """读 ``源侧symbol: 规范symbol`` 映射表。

    典型用途：iFinD 实测把北交所旧代码返回成新代码（请求 830799.BJ 得到 920799.BJ）。
    若档案口径要沿用 830799，就写 ``BJ920799: BJ830799``。空文件或 None 表示不映射。
    """
    if path is None or not Path(path).exists():
        return {}
    with Path(path).open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"alias 文件应是 `源代码: 规范代码` 的映射: {path}")
    return {str(k).upper(): str(v).upper() for k, v in data.items()}


def apply_aliases(
    frame: pl.DataFrame, aliases: dict[str, str]
) -> tuple[pl.DataFrame, int, list[str]]:
    """按 alias 表重写 symbol，返回 (新表, 命中行数, 映射后撞码的票)。

    映射后如果同一 symbol 出现重复 (symbol,date)，说明两只不同代码被映射成了同一主键 ——
    这是 alias 表写错了，交给上层报警，绝不静默去重。
    """
    if not aliases or frame.height == 0:
        return frame, 0, []
    out = frame.with_columns(
        pl.col("symbol")
        .replace_strict(aliases, default=None, return_dtype=pl.Utf8)
        .alias("_mapped")
    )
    remapped_rows = int(out.select(pl.col("_mapped").is_not_null().sum()).item())
    out = out.with_columns(pl.coalesce(["_mapped", "symbol"]).alias("symbol")).drop("_mapped")
    dupes = (
        out.group_by("symbol")
        .agg(pl.col("date").n_unique().alias("dates"), pl.len().alias("rows"))
        .filter(pl.col("rows") > pl.col("dates"))
    )
    collisions = [str(s) for s in dupes["symbol"].to_list()]
    return out.select(BARS_COLUMNS), remapped_rows, collisions


class DailyCanonicalizer:
    """把多份日线 raw 归并成 canonical 年分区。

    merge_mode:
      field（默认）  逐列挑"优先级最高且该列非空"的源。一次归并后，价格量额可以来自
                     Wind/iFinD，而 tradestatus/is_st 仍来自唯一提供它们的 baostock。
      row            整行择一个源（上一版行为，保留给需要"行内绝对同源"的场景）。
    """

    def __init__(
        self,
        store: PartitionStore,
        *,
        priority: dict[str, list[str]] | None = None,
        sources: dict[str, str] | None = None,
        merge_mode: str = "field",
    ) -> None:
        self.store = store
        self.priority = priority or dict(DEFAULT_PRIORITY)
        if merge_mode not in ("field", "row"):
            raise ValueError(f"merge_mode 只支持 field/row，收到 {merge_mode!r}")
        self.merge_mode = merge_mode
        # 源名 -> raw 数据集名。没有对应数据集的源在 load_frames 里被判缺勤，不参与归并。
        self.sources = sources or {
            "baostock": RAW_DATASET,
            "ifind": IFIND_RAW_DATASET,
        }

    def load_frames(
        self,
        aliases: dict[str, str] | None = None,
        *,
        start_year: int | None = None,
        end_year: int | None = None,
    ) -> tuple[dict[str, pl.DataFrame | None], int, list[str]]:
        """按登记的分区读回各源 raw，返回 (各源表, 代码映射命中行数, 映射后主键冲突票)。

        年份必须下推到 ``store.scan`` 做分区裁剪：全量 raw 实测 17,796,704 行 / 512 MB
        （27 个年分区），两个源都整表读进内存再筛要 4~5 GB，归并作业会先在这里炸。

        某源没有分区时置 None 并告警；但分区扫得到却读不出来必须抛——
        那属于"源在、数据坏了"，静默当"这个源没数据"会把坏分区从归并里抹掉。
        """
        aliases = aliases or {}
        frames: dict[str, pl.DataFrame | None] = {}
        remapped_rows = 0
        collisions: list[str] = []
        for source, dataset in self.sources.items():
            try:
                frame = self.store.scan(dataset, start_year, end_year).collect()
            except FileNotFoundError:
                logger.warning(f"{source} 的 raw 数据集 {dataset} 不存在，本次不参与归并")
                frames[source] = None
                continue
            except Exception as exc:
                raise RuntimeError(f"读取 {dataset} 失败: {type(exc).__name__}: {exc}") from exc
            frame = frame.drop([c for c in ("dt",) if c in frame.columns])
            if source == "ifind" and aliases:
                frame, moved, clash = apply_aliases(frame, aliases)
                remapped_rows += moved
                collisions.extend(clash)
            frames[source] = (
                frame.with_columns(pl.lit(source).alias(SOURCE_COLUMN))
                .select([*BARS_COLUMNS, SOURCE_COLUMN])
                .unique(subset=JOIN_KEYS, keep="last")
            )
        if collisions:
            logger.error(f"alias 映射后主键冲突，需人工裁定: {collisions[:10]}")
        return frames, remapped_rows, collisions

    def combine(self, frames: dict[str, pl.DataFrame]) -> pl.DataFrame:
        """按交易所优先级归并。粒度由 merge_mode 决定。"""
        parts = [f for f in frames.values() if f is not None and f.height]
        if not parts:
            raise FileNotFoundError("两个源的 raw 都没有数据，无法生成 canonical")
        # 必须是 vertical（纵向堆行）。各源已在 load_frames 里 select 成同一列序，所以按位置
        # 堆叠安全；写成 align/horizontal 会变成按行对齐，把行数少的那侧静默截掉。
        stacked = pl.concat(parts, how="vertical")
        ranked = stacked.with_columns(pl.col("symbol").str.slice(0, 2).alias("_exch"))
        rank_expr = pl.lit(_NO_RANK, dtype=pl.Int64)
        for exchange, order in self.priority.items():
            for position, source in enumerate(order):
                cond = (pl.col("_exch") == exchange) & (pl.col(SOURCE_COLUMN) == source)
                rank_expr = (
                    pl.when(cond).then(pl.lit(position, dtype=pl.Int64)).otherwise(rank_expr)
                )
        ranked = ranked.with_columns(rank_expr.alias("_rank"))
        keep = ranked.filter(pl.col("_rank") < _NO_RANK)
        dropped = ranked.height - keep.height
        if dropped:
            logger.warning(
                f"{dropped} 行落在未配置优先级的交易所，已丢弃；请检查 priority 配置"
            )
        if self.merge_mode == "row":
            merged = (
                keep.sort(JOIN_KEYS + ["_rank"])
                .unique(subset=JOIN_KEYS, keep="first")
                .with_columns(pl.col(SOURCE_COLUMN).alias(SOURCES_COLUMN))
            )
        else:
            merged = self._coalesce(keep)
        internals = [c for c in ("_exch", "_rank") if c in merged.columns]
        return merged.drop(internals).select(CANONICAL_COLUMNS).sort(JOIN_KEYS)

    def _coalesce(self, ranked: pl.DataFrame) -> pl.DataFrame:
        """字段级补齐：每一列都取「优先级最高且该列非空」的那个源。

        用 ``sort_by("_rank").drop_nulls().first()`` 而不是先整表 sort 再 ``first()``：
        group_by 的组内顺序不属于公开契约，把排序写进表达式，规则才是确定可复算的。
        某列在所有候选源上都为空时 ``first()`` 自然返回 null，不会拿别的源的值瞎填。
        """
        aggs = [
            pl.col(SOURCE_COLUMN).sort_by("_rank").first().alias(SOURCE_COLUMN),
            *[
                pl.col(c).sort_by("_rank").drop_nulls().first().alias(c)
                for c in BARS_COLUMNS
                if c not in JOIN_KEYS
            ],
            pl.col(SOURCE_COLUMN)
            .sort_by("_rank")
            .unique(maintain_order=True)
            .implode()
            .list.join("+")
            .alias(SOURCES_COLUMN),
        ]
        return ranked.group_by(JOIN_KEYS, maintain_order=True).agg(aggs)

    def run(
        self,
        *,
        start_year: int | None = None,
        end_year: int | None = None,
        aliases: dict[str, str] | None = None,
        write: bool = True,
    ) -> UnifyReport:
        frames, remapped, collisions = self.load_frames(
            aliases, start_year=start_year, end_year=end_year
        )
        report = UnifyReport(
            start_year=start_year,
            end_year=end_year,
            remapped=remapped,
            unresolved_alias=collisions,
        )
        report.rows_by_source = {
            src: int(f.height) for src, f in frames.items() if f is not None
        }
        keys = {src: _key_set(f) for src, f in frames.items() if f is not None and f.height}
        if len(keys) == 2:
            names = list(keys)
            ka, kb = keys[names[0]], keys[names[1]]
            report.overlap_rows = len(ka & kb)
            # "仅某源"按键集差统计，不看优先级：它回答的是"哪个源独家覆盖了哪些票"
            report.baostock_only_rows = len(ka - kb) if names[0] == "baostock" else len(kb - ka)
            report.ifind_only_rows = len(kb - ka) if names[1] == "ifind" else len(ka - kb)

        try:
            chosen = self.combine(frames)
        except FileNotFoundError as exc:
            # 年份下推后，"区间内没有分区" 会走到这里：这是空结果，不是崩溃
            report.skipped_reason = f"{exc}（区间 {start_year}-{end_year}）"
            logger.warning(report.skipped_reason)
            return report
        if chosen.height == 0:
            report.skipped_reason = "归并结果为空，未写分区"
            logger.warning(report.skipped_reason)
            return report

        gate = run_quality_gate(chosen, strict=False, raise_on_fail=True)
        soft = [str(r["name"]) for r in gate.details["results"] if not r["passed"]]
        if soft:
            logger.warning(f"canonical 软告警（不阻断）: {soft}")

        by_year = _count_by_year(chosen)
        if not write:
            report.rows_by_partition = by_year
            logger.info(f"dry-run（未落盘）: {report.summary()}")
            return report

        source_label = "+".join(
            f"{ex}:{'>'.join(order)}" for ex, order in sorted(self.priority.items())
        )
        for year in sorted(by_year):
            frame = chosen.filter(pl.col("date").dt.year() == int(year))
            record = self.store.write_partition(
                CANONICAL_DATASET,
                year,
                frame,
                source=source_label,
                sort_keys=JOIN_KEYS,
                issues=tuple(
                    f"rows_by_source={src}={n}" for src, n in sorted(report.rows_by_source.items())
                ),
            )
            report.rows_by_partition[year] = record.rows
        logger.info(report.summary())
        return report

    def reconcile(
        self,
        *,
        start_year: int | None = None,
        end_year: int | None = None,
        fields: tuple[str, ...] = ("open", "high", "low", "close", "volume", "amount"),
    ) -> pl.DataFrame:
        """两源重叠部分的逐字段偏差统计 —— 归并之外还想要的是"两个源到底差多少"。

        每行一个字段，给出可比行数、不一致行数、最大绝对偏差与最大相对偏差。
        """
        frames, _moved, _clash = self.load_frames(start_year=start_year, end_year=end_year)
        left, right = frames.get("baostock"), frames.get("ifind")
        if left is None or right is None or not left.height or not right.height:
            raise FileNotFoundError("需要两个源都有 raw 才能对账")
        left = left.drop(SOURCE_COLUMN)
        right = right.drop(SOURCE_COLUMN)
        joined = left.join(right, on=JOIN_KEYS, how="inner", suffix="_ifind")
        rows: list[dict[str, Any]] = []
        for field_name in fields:
            a, b = pl.col(field_name), pl.col(f"{field_name}_ifind")
            both = joined.filter(a.is_not_null() & b.is_not_null())
            if both.height == 0:
                rows.append(
                    {"field": field_name, "comparable_rows": 0, "mismatch_rows": 0,
                     "max_abs_diff": None, "max_rel_diff": None}
                )
                continue
            diff = (b - a).abs()
            rel = diff / a.abs().clip(lower_bound=1e-12)
            stats = both.select(
                pl.len().alias("comparable_rows"),
                (diff > 1e-9).sum().alias("mismatch_rows"),
                diff.max().alias("max_abs_diff"),
                rel.max().alias("max_rel_diff"),
            ).row(0, named=True)
            rows.append({"field": field_name, **stats})
        return pl.DataFrame(rows)


def _count_by_year(frame: pl.DataFrame) -> dict[str, int]:
    grouped = frame.group_by(frame["date"].dt.year().cast(pl.Utf8).alias("year")).agg(pl.len())
    return {
        str(row["year"]): int(row["len"]) for row in grouped.sort("year").iter_rows(named=True)
    }


def _key_set(frame: pl.DataFrame) -> set[tuple[str, Any]]:
    return set(zip(frame["symbol"].to_list(), frame["date"].to_list(), strict=True))
