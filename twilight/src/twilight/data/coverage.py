"""覆盖度引擎：从盘上已有分区反推缺口，产出「这次到底要从哪个源发几次请求」的计划。

三条设计决定，都是为了解决你提的「不重复拉相同数据」和「一次批量、发之前先确认」：

1. **覆盖状态从分区文件反推，不另建水位线。** 各源的 raw 分区本身就是"我已经有哪些
   (symbol,date)"的事实记录；再存一份 state 文件就会出现两份真相，漂移只是时间问题。
   （与你既有的「按稳定主键认同一实体，而不是手工修一条」纪律一致。）
2. **按字段指派供给源，再按 bundle 合并请求。** 一个字段只由"能带回它的最高优先源"负责，
   于是同一批字段天然落在同一个 bundle 请求里，不会出现 baostock 和 iFinD 各拉一遍相同
   (symbol,date) 的浪费；而 tradestatus 这类只有部分源提供的列会被单独指派，不会连累价格列。
   但"最高优先"必须让位于额度：iFinD 每月只有 5 次，全市场一周的缺口就能要上百次，
   此时逐字段退到下一位能覆盖整组字段的源（baostock 无额度），而不是把整张计划钉死。
3. **计划必须先过配额闸门才允许执行。** 所有候选源都装不下时，缺口照实登记并 blocked，
   不发出任何请求。iFinD 是 5 次/月、单次 100 行的量级，没有这道闸门，
   一个"顺手补一下北交所"的念头就会在两次调用里把整月额度花光。

本模块**不发任何请求**：它只读本地分区并输出计划。真正执行由 ``data fetch --apply`` 承担。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

import polars as pl

from twilight.core.logger import logger
from twilight.data.sources.base import BARS_COLUMNS
from twilight.data.sources.registry import Bundle, Registry, SourceCapability
from twilight.data.store import PartitionStore

MAX_MISSING_DATES_SHOWN = 6


@dataclass(frozen=True)
class Assignment:
    """一个字段指派给哪个源的哪个 bundle。"""

    field: str
    source: str
    bundle: str
    dataset: str


@dataclass
class Gap:
    """某个源某个 bundle 上还缺的行。"""

    source: str
    bundle: str
    dataset: str
    fields: tuple[str, ...]
    rows_missing: int
    symbols_missing: int
    calls: int
    rows_cap: int | None = None
    codes_cap: int | None = None
    sample: list[str] = field(default_factory=list)

    def describe(self) -> str:
        limits = []
        if self.codes_cap:
            limits.append(f"每次 ≤{self.codes_cap} 只")
        if self.rows_cap:
            limits.append(f"≤{self.rows_cap} 行")
        budget = "、".join(limits) or "不限"
        return (
            f"{self.source}/{self.bundle} -> {self.dataset}: 缺 {self.rows_missing} 行"
            f"（{self.symbols_missing} 只票）需 {self.calls} 次请求"
            f"（{budget}，字段 {','.join(self.fields)}）"
        )


def calls_for(
    cap: SourceCapability, fields: Sequence[str], rows: set[tuple[str, date]]
) -> int:
    """这批缺口最少要发几次请求。

    两个约束都要算，取大者：单次行数上限（iFinD 100 行）与单次代码数上限
    （baostock 1 只、iFinD 5 只、Wind 50 只）。只按行数算时，baostock 的
    5,565 只票会被估成 1 次请求 —— 计划里"要几次"这个数字就失去意义了。
    """
    if not rows:
        return 0
    by_rows = math.ceil(len(rows) / cap.rows_per_call(len(fields)))
    symbols = len({symbol for symbol, _ in rows})
    by_codes = math.ceil(symbols / cap.max_codes_per_call) if cap.max_codes_per_call else 1
    return max(by_rows, by_codes)


@dataclass
class FetchPlan:
    """一次批量调取的完整方案。"""

    start: date
    end: date
    universe_size: int
    trading_days: int
    assignments: tuple[Assignment, ...]
    gaps: list[Gap]
    unfillable: dict[str, tuple[str, ...]]
    blocked: list[str]
    already_covered_rows: int = 0

    @property
    def total_calls(self) -> int:
        return sum(g.calls for g in self.gaps)

    @property
    def executable(self) -> bool:
        return bool(self.gaps) and not self.blocked

    def summary(self) -> str:
        head = (
            f"窗口 {self.start}~{self.end}（{self.trading_days} 个交易日）× "
            f"{self.universe_size} 只票；盘上已覆盖 {self.already_covered_rows} 行"
        )
        if not self.gaps:
            return f"{head}；无缺口，不需要任何调取"
        body = "；".join(g.describe() for g in self.gaps)
        return f"{head}；共需 {self.total_calls} 次请求：{body}"


def _years(start: date, end: date) -> tuple[int, int]:
    return start.year, end.year


def read_coverage(
    store: PartitionStore, bundle: Bundle, *, start: date, end: date
) -> dict[str, set[date]]:
    """读某源某 bundle 已覆盖的 (symbol -> 有数据的日期集合)。

    只投影必要列并按年裁剪分区：全量 raw 实测 17,796,704 行，整表读进内存只为算覆盖度是浪费。
    锚列（开高低收）任一为空的行**不算覆盖** —— 源侧的占位/退化行（实测 iFinD 会给只有收盘价、
    其余全空的非交易日行）如果算成已覆盖，缺口就永远是 0，作业会安静地不再补数。
    """
    lo, hi = _years(start, end)
    try:
        existing_cols = set(store.scan(bundle.dataset, lo, hi).collect_schema().names())
    except FileNotFoundError:
        return {}
    anchors = tuple(a for a in bundle.effective_anchors if a in existing_cols)
    wanted = ["symbol", "date", *anchors]
    try:
        frame = store.scan(bundle.dataset, lo, hi).select(wanted).collect()
    except Exception as exc:
        raise RuntimeError(f"读覆盖度失败 {bundle.dataset}: {type(exc).__name__}: {exc}") from exc
    if anchors:
        # 必须用 * 展开：pl.all_horizontal 收的是位置参数，传一个生成器进去不会报错，
        # 但过滤条件根本不生效，占位行会被当成"已覆盖"，缺口于是永远是 0。
        frame = frame.filter(pl.all_horizontal(*[pl.col(c).is_not_null() for c in anchors]))
    out: dict[str, set[date]] = {}
    for row in frame.group_by("symbol").agg(pl.col("date")).iter_rows(named=True):
        out[str(row["symbol"])] = {d for d in row["date"] if d is not None}
    return out


@dataclass(frozen=True)
class CoverageStats:
    """某个源某个数据集在窗口内的落盘概况（只算通过锚列检查的行）。"""

    dataset: str
    source: str
    bundle: str
    rows: int
    symbols: int
    first: date | None
    last: date | None
    anchors: tuple[str, ...]


def describe_coverage(
    store: PartitionStore, bundle: Bundle, *, source: str, start: date, end: date
) -> CoverageStats:
    """聚合式覆盖度：不把 symbol→日期全集读进内存，给 CLI 出概况用。"""
    lo, hi = _years(start, end)
    try:
        existing_cols = set(store.scan(bundle.dataset, lo, hi).collect_schema().names())
    except FileNotFoundError:
        return CoverageStats(bundle.dataset, source, bundle.name, 0, 0, None, None, ())
    anchors = tuple(a for a in bundle.effective_anchors if a in existing_cols)
    lf = store.scan(bundle.dataset, lo, hi).select("symbol", "date", *anchors)
    if anchors:
        lf = lf.filter(pl.all_horizontal(*[pl.col(c).is_not_null() for c in anchors]))
    row = lf.select(
        pl.len().alias("rows"),
        pl.col("symbol").n_unique().alias("symbols"),
        pl.col("date").min().alias("first"),
        pl.col("date").max().alias("last"),
    ).collect().row(0, named=True)
    return CoverageStats(
        dataset=bundle.dataset,
        source=source,
        bundle=bundle.name,
        rows=int(row["rows"]),
        symbols=int(row["symbols"]),
        first=row["first"],
        last=row["last"],
        anchors=anchors,
    )


def observed_trading_days(
    store: PartitionStore, datasets: Sequence[str], *, start: date, end: date
) -> list[date]:
    """从盘上已有分区反推"这段时间里哪些天确实有行情"。

    用途：``data plan`` 不联网也能算出需求集合。盘上任何一只票在某天有一行，
    那天就是交易日；窗口内盘上一行都没有时返回空表，调用方必须把它当成
    "算不出日历"，而不是"没有缺口"。
    """
    days: set[date] = set()
    for dataset in dict.fromkeys(datasets):
        try:
            lf = store.scan(dataset, start.year, end.year).select("date")
        except FileNotFoundError:
            continue
        except Exception as exc:
            logger.warning(f"推断交易日历时跳过 {dataset}: {type(exc).__name__}: {exc}")
            continue
        try:
            values = lf.collect()["date"].to_list()
        except Exception as exc:
            logger.warning(f"读取 {dataset} 的日期列失败: {type(exc).__name__}: {exc}")
            continue
        days.update(d for d in values if d is not None and start <= d <= end)
    return sorted(days)


def required_rows(
    universe: Sequence[str], calendar: Sequence[date], exchanges: Iterable[str] | None = None
) -> dict[str, list[date]]:
    """需要的 (symbol -> 应覆盖的交易日)。

    日历为空时返回 ``{}`` 并告警，而不是给每只票挂一个空日期列表：没有日历就没有需求集合，
    此时任何"零缺口"结论都是假的（把"算不出该有什么"混同于"已经全有了"）。
    """
    if not calendar:
        logger.warning("交易日历为空：无法确定需求集合，本次不产出任何缺口结论")
        return {}
    allowed = set(exchanges) if exchanges is not None else None
    out: dict[str, list[date]] = {}
    for symbol in universe:
        if allowed is not None and symbol[:2] not in allowed:
            continue
        out[symbol] = list(calendar)
    return out


def _providers_per_field(
    fields: Sequence[str], *, exchange: str, granularity: str, registry: Registry
) -> tuple[dict[str, list[tuple[SourceCapability, Bundle]]], list[str]]:
    """逐字段列出候选源（按优先级），并把无源可填的字段单独交出来。

    价格列不会因为「北交所没有 tradestatus 来源」被整体拖走 —— 这两件事分开判。
    """
    per_field: dict[str, list[tuple[SourceCapability, Bundle]]] = {}
    missing: list[str] = []
    for f in fields:
        providers = registry.sources_for([f], granularity=granularity, exchange=exchange)  # type: ignore[arg-type]
        if providers:
            per_field[f] = providers
        else:
            missing.append(f)
    return per_field, missing


def _common_providers(
    group_fields: Sequence[str],
    per_field: dict[str, list[tuple[SourceCapability, Bundle]]],
    *,
    granularity: str,
    registry: Registry,
) -> list[tuple[SourceCapability, Bundle]]:
    """按第一个字段的优先顺序，返回「一个 bundle 能带回整组字段」的候选源。

    组内字段的首选源相同，但退路未必一致：只接受能覆盖**整组**字段的源。
    拆成两个源分头取，会多一次请求、多一份额度消耗，还多一次对账。
    """
    names = {f: {cap.name for cap, _ in per_field[f]} for f in group_fields}
    out: list[tuple[SourceCapability, Bundle]] = []
    for name in (cap.name for cap, _ in per_field[group_fields[0]]):
        if not all(name in names[f] for f in group_fields):
            continue
        cap = registry.get(name)
        bundle = next(
            (b for b in cap.bundles if b.granularity == granularity and b.covers(group_fields)),
            None,
        )
        if bundle is not None:
            out.append((cap, bundle))
    return out


@dataclass
class _Slot:
    """按 (源, bundle, 数据集) 累计缺口的可变累加器。

    缺口存 (symbol, date) 集合而不是计数：同一源可能被两组字段先后选中，
    计数相加会把同一行算两遍，而一次 bundle 请求本来就能同时带回两组字段。
    """

    cap: SourceCapability
    bundle: Bundle
    fields: list[str] = field(default_factory=list)
    rows: set[tuple[str, date]] = field(default_factory=set)

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.cap.name, self.bundle.name, self.bundle.dataset)

    def calls(self) -> int:
        return calls_for(self.cap, self.fields, self.rows)


def build_plan(
    store: PartitionStore,
    *,
    universe: Sequence[str],
    calendar: Sequence[date],
    start: date,
    end: date,
    fields: Sequence[str] = BARS_COLUMNS,
    granularity: str = "daily",
    registry: Registry | None = None,
) -> FetchPlan:
    """产出计划。不发请求，只算缺口、请求数与配额可行性。

    路由规则：字段组先按最高优先源试算请求数，装得下就归它；装不下就整体退到下一位
    能覆盖整组字段的源（baostock 无额度）。退到哪儿都装不下时，缺口照实登记并 blocked。
    这条规则是「可信源优先」与「不浪费额度」的接缝：iFinD 的 5 次/月只够补小额缺口，
    全市场一周的缺口本来就该由无额度的 baostock 承担。
    """
    registry = registry or Registry()
    required = required_rows(universe, calendar)
    total_required = sum(len(d) for d in required.values())
    accum: dict[tuple[str, str, str], _Slot] = {}
    planned_calls: dict[str, int] = {}
    rows_with_gap: set[tuple[str, date]] = set()
    unfillable: dict[str, tuple[str, ...]] = {}
    coverage_cache: dict[tuple[str, str], dict[str, set[date]]] = {}

    def gap_of(
        cap: SourceCapability, bundle: Bundle, subset: dict[str, list[date]]
    ) -> set[tuple[str, date]]:
        cache_key = (cap.name, bundle.name)
        if cache_key not in coverage_cache:
            coverage_cache[cache_key] = read_coverage(store, bundle, start=start, end=end)
        covered = coverage_cache[cache_key]
        return {
            (symbol, day)
            for symbol, days in subset.items()
            for day in days
            if day not in covered.get(symbol, set())
        }

    # 按交易所分别路由：北交所只有 iFinD 能供价格，沪深则有 baostock 兜底。
    # 混在一起算会让"谁该负责哪只票"变成全局最优难题，而按交易所切是确定且可解释的。
    for exchange in sorted({s[:2] for s in required}):
        subset = {s: d for s, d in required.items() if s.startswith(exchange)}
        per_field, missing = _providers_per_field(
            fields, exchange=exchange, granularity=granularity, registry=registry
        )
        if missing:
            unfillable[exchange] = tuple(missing)
            logger.warning(f"{exchange} 无可用源能带回: {missing}")
        if not per_field:
            continue

        first_groups: dict[tuple[str, str, str], tuple[int, list[str]]] = {}
        for f, providers in per_field.items():
            cap, bundle = providers[0]
            key = (cap.name, bundle.name, bundle.dataset)
            tier, cols = first_groups.get(key, (cap.tier, []))
            cols.append(f)
            first_groups[key] = (tier, cols)

        # 可信源先挑：组按 tier 排序，让 iFinD 的 5 次额度先被小额缺口用掉，
        # 大额缺口再退到无额度的 baostock，而不是先到先得把额度耗在批量历史上。
        ordered = [
            cols
            for _, cols in sorted(
                first_groups.values(), key=lambda item: (item[0], len(item[1]))
            )
        ]
        for group_fields in ordered:
            common = _common_providers(
                group_fields, per_field, granularity=granularity, registry=registry
            )
            chosen: tuple[SourceCapability, Bundle, set[tuple[str, date]]] | None = None
            for cap, bundle in common:
                gap = gap_of(cap, bundle, subset)
                slot = accum.get((cap.name, bundle.name, bundle.dataset))
                fields_after = list(dict.fromkeys([*(slot.fields if slot else []), *group_fields]))
                merged_rows = (slot.rows if slot else set()) | gap
                calls_after = (
                    math.ceil(len(merged_rows) / cap.rows_per_call(len(fields_after)))
                    if merged_rows
                    else 0
                )
                before = slot.calls() if slot else 0
                projected = planned_calls.get(cap.name, 0) + calls_after - before
                if cap.budget_error(projected) is None:
                    chosen = (cap, bundle, gap)
                    break
            if chosen is None:
                # 所有候选都装不下：按第一候选登记，交给末尾的 blocked 闸门，
                # 输出里能看到"差多少次"，而不是静默把缺口藏起来。
                cap, bundle = common[0]
                chosen = (cap, bundle, gap_of(cap, bundle, subset))
            cap, bundle, gap = chosen
            slot = accum.setdefault(
                (cap.name, bundle.name, bundle.dataset), _Slot(cap=cap, bundle=bundle)
            )
            before = slot.calls()
            slot.fields = list(dict.fromkeys([*slot.fields, *group_fields]))
            slot.rows |= gap
            planned_calls[cap.name] = planned_calls.get(cap.name, 0) + slot.calls() - before
            rows_with_gap |= gap

    gaps: list[Gap] = []
    assignments: dict[tuple[str, str, str, str], Assignment] = {}
    for _, slot in sorted(accum.items()):
        for f in slot.fields:
            assignments[(f, slot.cap.name, slot.bundle.name, slot.bundle.dataset)] = Assignment(
                field=f, source=slot.cap.name, bundle=slot.bundle.name, dataset=slot.bundle.dataset
            )
        if not slot.rows:
            continue
        gaps.append(
            Gap(
                source=slot.cap.name,
                bundle=slot.bundle.name,
                dataset=slot.bundle.dataset,
                fields=tuple(slot.fields),
                rows_missing=len(slot.rows),
                symbols_missing=len({s for s, _ in slot.rows}),
                calls=calls_for(slot.cap, slot.fields, slot.rows),
                rows_cap=slot.cap.max_rows_per_call,
                codes_cap=slot.cap.max_codes_per_call,
                sample=sorted({s for s, _ in slot.rows})[:MAX_MISSING_DATES_SHOWN],
            )
        )

    blocked: list[str] = []
    per_source: dict[str, int] = {}
    for gap in gaps:
        per_source[gap.source] = per_source.get(gap.source, 0) + gap.calls
    for source_name, calls in per_source.items():
        reason = registry.get(source_name).budget_error(calls)
        if reason:
            blocked.append(reason)

    plan = FetchPlan(
        start=start,
        end=end,
        universe_size=len(universe),
        trading_days=len(calendar),
        assignments=tuple(assignments.values()),
        gaps=gaps,
        unfillable=unfillable,
        blocked=blocked,
        already_covered_rows=total_required - len(rows_with_gap),
    )
    if blocked:
        logger.error("计划被配额闸门拦下: " + "；".join(blocked))
    return plan
