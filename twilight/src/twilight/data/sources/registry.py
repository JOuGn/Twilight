"""多源能力登记表：把「哪个源能填什么、一次能给多少、有多少额度」写成数据而不是注释。

为什么要有这一层：三个源的约束差着量级，而它们决定采集方案长什么样。

- iFinD 的自然语言取数：**5 次/月**（用户 2026-11-04 告知），单次应答**硬截 100 行**且超限
  静默抽样（实测），复权/单位口径在应答正文里。→ 只能当月度手术刀，不能做任何常规采集。
- Wind 云端 MCP（endpoint 见 App 配置 `https://mcp.wind.com.cn/vserver_index_data/mcp/`）：
  官方 skill 文档要求**默认串行**、批量前先探针一个标的、`*_price_indicators` 单次
  **≤50 个代码**；配额为每日积分 + 每日调用次数上限（二手来源，档位待用户核实）。
  → 是行情序列唯一有真批量能力的源。
- baostock：免费无额度、无行截，但**结构性没有北交所**，且会话会整体失效需重登。

每个源声明它提供的 **bundle**（一次请求能一起带回的列集合）而不是逐列声明：
一次调用要么带回整个 bundle，要么什么都没带回，所以 bundle 才是覆盖与成本的正确粒度。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from twilight.data.sources.base import BARS_COLUMNS, INTRADAY_COLUMNS

Granularity = Literal["daily", "intraday"]

# 覆盖判定的默认锚列：这几列全非空才算「这个 bundle 在这一行真的取到了」。
# 用开高低收而不是 turn —— 换手率在源侧本来就允许缺失，拿它当锚会把有数据的行误判成缺口。
DEFAULT_ANCHORS: tuple[str, ...] = ("open", "high", "low", "close")


@dataclass(frozen=True)
class Bundle:
    """一个源能一次性带回的列集合。

    锚列挂在 bundle 上而不是按名字去查表：各源的 bundle 名字不同（baostock 叫 ``bars``、
    iFinD 叫 ``bars_core``），靠名字映射会在名字对不上时**静默不做过滤**，
    于是占位行被当成已覆盖、缺口永远是 0 —— 2026-11-04 写测试时踩到了这个。
    """

    name: str
    granularity: Granularity
    fields: tuple[str, ...]
    dataset: str
    """落盘的 raw 数据集名。每个源每个 bundle 一张自己的 append-only 表。"""

    anchor_fields: tuple[str, ...] = DEFAULT_ANCHORS

    def covers(self, wanted: Sequence[str]) -> bool:
        return all(f in self.fields for f in wanted)

    @property
    def effective_anchors(self) -> tuple[str, ...]:
        """锚列里真正属于本 bundle 的那几列（空元组表示该 bundle 不做锚判定）。"""
        return tuple(a for a in self.anchor_fields if a in self.fields)


@dataclass(frozen=True)
class SourceCapability:
    """一个源的全部约束。quota_verified 决定能不能进取数计划。"""

    name: str
    bundles: tuple[Bundle, ...]
    exchanges: frozenset[str]
    tier: int
    """1 = 默认可靠（Wind / iFinD），2 = 免费兜底（baostock）。字段级归并按 tier 排序。"""

    max_rows_per_call: int | None = None
    max_codes_per_call: int | None = None
    calls_per_month: int | None = None
    calls_per_day: int | None = None
    serial_only: bool = False
    probe_first: bool = False
    history_backfillable: bool = True
    available: bool = True
    quota_verified: bool = False
    notes: str = ""

    def bundle_for(self, name: str) -> Bundle | None:
        return next((b for b in self.bundles if b.name == name), None)

    def bundles_covering(self, fields: Sequence[str], granularity: Granularity) -> list[Bundle]:
        return [
            b
            for b in self.bundles
            if b.granularity == granularity and b.covers(fields)
        ]

    def budget_error(self, requested_calls: int) -> str | None:
        """把请求数撞进额度，返回人话版拒绝理由；None 表示装得下。"""
        if self.calls_per_month is not None and requested_calls > self.calls_per_month:
            return (
                f"{self.name} 月度额度 {self.calls_per_month} 次，本计划要 {requested_calls} 次"
            )
        if self.calls_per_day is not None and requested_calls > self.calls_per_day:
            return f"{self.name} 单日额度 {self.calls_per_day} 次，本计划要 {requested_calls} 次"
        return None

    def rows_per_call(self, fields_per_row: int) -> int:
        """单次请求能装多少行 = 行数上限与「单元格上限 ÷ 每行字段数」取小。"""
        by_row = self.max_rows_per_call or 10_000
        by_cell = by_row  # 没有单元格口径时不额外收紧
        return max(1, min(by_row, by_cell))


# ─── 三源的实测/文档登记 ──────────────────────────────────────────────────────

_DAILY_FIELDS = tuple(BARS_COLUMNS)
_INTRADAY_FIELDS = tuple(INTRADAY_COLUMNS)
# iFinD 的日频应答结构上没有这两列（实测），诚实登记为不提供，而不是登记成"提供但常为空"
_IFIND_DAILY_FIELDS = tuple(c for c in BARS_COLUMNS if c not in ("tradestatus", "is_st"))

BAOSTOCK = SourceCapability(
    name="baostock",
    bundles=(
        Bundle("bars", "daily", _DAILY_FIELDS, "daily_bars_raw"),
        Bundle(
            "adjust",
            "daily",
            ("fore_factor", "back_factor", "adjust_factor"),
            "adjust_factors_raw",
        ),
    ),
    exchanges=frozenset({"SH", "SZ"}),  # 实测 query_stock_basic 只有 sh/sz 前缀
    tier=2,
    max_rows_per_call=None,  # 单票全历史一次带回
    max_codes_per_call=1,
    serial_only=True,
    history_backfillable=True,
    available=True,
    quota_verified=True,
    notes="免费无额度；北交所 0 行是源侧硬缺口；会话会整体失效需自动重登",
)

IFIND = SourceCapability(
    name="ifind",
    bundles=(
        Bundle("bars_core", "daily", _IFIND_DAILY_FIELDS, "daily_bars_ifind_raw"),
        Bundle("minute_bars", "intraday", _INTRADAY_FIELDS, "hourly_bars_raw"),
    ),
    exchanges=frozenset({"SH", "SZ", "BJ"}),
    tier=1,
    max_rows_per_call=100,  # 实测硬截，超限静默抽样
    max_codes_per_call=5,  # 自然语言问句建议 ≤5 证券 × ≤5 指标
    calls_per_month=5,  # 用户 2026-11-04 告知
    serial_only=True,
    history_backfillable=True,
    available=True,
    quota_verified=True,
    notes=(
        "月度 5 次是硬天花板：5 次 × 100 行 = 500 行/月。"
        "highfreq 通道实测单次 1200 行未见截断，是否同计这 5 次待用户核实用量页"
    ),
)

WIND = SourceCapability(
    name="wind",
    bundles=(
        Bundle("index_bars", "daily", _DAILY_FIELDS, "daily_bars_wind_index_raw"),
        Bundle("index_minute_bars", "intraday", _INTRADAY_FIELDS, "minute_bars_wind_index_raw"),
    ),
    exchanges=frozenset({"SH", "SZ", "BJ"}),
    tier=1,
    max_rows_per_call=100,  # 8000 单元格 ÷ 约 60 列宽，保守值；待实测收紧
    max_codes_per_call=50,  # 官方 skill 文档：price_indicators 单次 ≤50 代码
    calls_per_day=1000,  # 二手来源，档位待核实
    serial_only=True,
    probe_first=True,  # 官方 skill 文档：批量前必须先探针 1 个标的
    history_backfillable=True,
    # available=False 的含义：本会话内没有任何已证实的"个股历史行情"工具。
    # wind_index_data 只服务指数；wind-stock-research 的 15 个工具边界写明不覆盖历史 K 线；
    # wind-general-data / fic / futures / options 四个服务器返回 0 工具。
    available=False,
    quota_verified=False,
    notes=(
        "云端 MCP，无需本地终端；个股历史 K 线是否有通道未证实（分叉探针待批准）。"
        "额度是每日积分 + 每日 1000 次（二手来源）"
    ),
)

DEFAULT_SOURCES: tuple[SourceCapability, ...] = (WIND, IFIND, BAOSTOCK)


@dataclass
class Registry:
    """按名字取能力，并回答"谁能填这批字段"。"""

    sources: dict[str, SourceCapability] = field(default_factory=dict)
    """字段 -> 允许的源顺序（tier 小的赢，同 tier 按登记顺序）。"""
    priority: dict[str, list[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.sources:
            self.sources = {s.name: s for s in DEFAULT_SOURCES}
        if not self.priority:
            self.priority = {
                "SH": [s.name for s in self.usable(order_by_priority=True)],
                "SZ": [s.name for s in self.usable(order_by_priority=True)],
                "BJ": [s.name for s in self.usable(order_by_priority=True)],
            }

    def usable(self, *, order_by_priority: bool = False) -> list[SourceCapability]:
        """只返回"能采集且额度已核实"的源。

        关键纪律：available=False 或 quota_verified=False 的源**不能进计划**。
        把一个还没证实有能力、额度没核实的源排进采集计划，等于让作业去发一批注定失败的请求，
        而 iFinD 那种 5 次/月的额度，失败也照样扣次数。
        """
        ordered = list(self.sources.values())
        if order_by_priority:
            declared = {s.name: i for i, s in enumerate(DEFAULT_SOURCES)}
            ordered = sorted(ordered, key=lambda s: (s.tier, declared.get(s.name, 99)))
        return [s for s in ordered if s.available and s.quota_verified]

    def get(self, name: str) -> SourceCapability:
        try:
            return self.sources[name]
        except KeyError as exc:
            raise KeyError(f"未登记的取数源: {name}") from exc

    def exchanges_of(self, symbol: str) -> str:
        return symbol[:2]

    def sources_for(
        self,
        fields: Sequence[str],
        *,
        granularity: Granularity = "daily",
        exchange: str | None = None,
        restrict: Iterable[str] | None = None,
    ) -> list[tuple[SourceCapability, Bundle]]:
        """按优先级返回 (源, bundle) 能一次性带回这批字段的组合。"""
        allowed = set(restrict) if restrict is not None else None
        out: list[tuple[SourceCapability, Bundle]] = []
        order = (
            self.priority.get(exchange or "SH", [s.name for s in self.sources.values()])
        )
        for name in order:
            if allowed is not None and name not in allowed:
                continue
            cap = self.sources.get(name)
            if cap is None or not cap.available or not cap.quota_verified:
                continue
            if exchange is not None and exchange not in cap.exchanges:
                continue
            for bundle in cap.bundles_covering(fields, granularity):
                out.append((cap, bundle))
                break
        return out

    def unfillable_fields(
        self, fields: Sequence[str], *, exchange: str, granularity: Granularity = "daily"
    ) -> tuple[str, ...]:
        """在这个交易所上，没有任何可用源能带回的字段（逐字段判定）。

        典型答案就是北交所的 tradestatus/is_st —— 只有 baostock 有这两列，而它没有北交所。
        这个结论必须被程序说出来，而不是等下游算 ST 过滤时静默拿到全 null。

        逐字段判定而不是"有没有一个 bundle 能一次带回全部字段"：后者会把价格列也一起
        报成无源可填，因为没有任何单一 bundle 同时覆盖价格与停牌标记。
        """
        return tuple(
            f
            for f in fields
            if not self.sources_for([f], granularity=granularity, exchange=exchange)
        )


def default_priority(registry: Registry | None = None) -> dict[str, list[str]]:
    """归并层的优先级唯一来源：登记表里"可用且额度已核实"的源，按 tier 排序。

    为什么不让 canonical.py 自己写死一份顺序：那样 Wind 一旦在归并层被排到首位、却还没被
    证实有个股历史通道（或额度还没核实），归并就会静默偏向一个不存在的源。顺序必须由
    同一张能力表推导，登记表说它不可用，归并层就不可能选到它。
    """
    reg = registry or Registry()
    names = [s.name for s in reg.usable(order_by_priority=True)]
    return {exchange: list(names) for exchange in ("SH", "SZ", "BJ")}
