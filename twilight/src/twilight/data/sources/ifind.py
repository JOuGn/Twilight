"""同花顺 iFinD MCP 适配器（日线 + 日内定周期线）。

下列前提全部来自 2026-11-04 对当前密钥的实测取证，不是文档推断：

1. ``list_tools("stock")`` 实际返回 10 个工具，**没有任何结构化批量历史接口**。
   日线历史只能走 ``get_stock_performance``（自然语言 query），返回 markdown 表格，
   且服务端把单次应答硬截到 **100 行**：超出时正文出现「为您找到N条数据，以下为部分数据」，
   并且是**静默抽样**——不报错、行数正好 100。所以解析路径必须先识别这个标记，
   否则会把抽样结果当完整序列存进 raw。（对应 baostock 适配器里那条"静默降级会把缺数据
   当成停牌存进 raw"的同一纪律。）
2. ``get_stock_performance`` 的日期语义不可全信：请求 20260901-20261104 实测返回 65 行
   （区间内约 46 个交易日），会多给区间外的日期。所以窗口按交易日历切，落库前再用日历反过滤。
3. 日内线只有 ``stock_highfreq_quotes``：结构化参数、返回干净 JSON ``tables``，
   symbols ≤10、indicators ≤10，interval ∈ 1/3/5/10/15/30/60。它**没有日期参数**，
   实测额外传 ``startDate``/``end_date`` 会被忽略、仍返回当日 → 历史小时线不可回填，
   只能每个交易日收盘后捕获、从今天起累积。
4. 单位口径与 baostock raw 实测一致（SZ000001 2026-09-30：turn 0.5387 vs raw 0.5387，
   成交量 1.0454 亿股 vs raw 104535745 股，成交额 12.0581 亿元 vs raw 1205814857.64 元），
   价也一致。但 iFinD 的量额是**四舍五入后的显示值**（相对误差 ~4e-5）。因此 canonical
   归并里沪深以 baostock 为主源，iFinD 只补它覆盖不到的票（北交所）。
5. 代码写法陷阱：请求 830799.BJ / 430047.BJ 实测返回 920799.BJ / 920047.BJ（北交所代码切换
   后的新代码）。按 ``normalize`` 会落成 BJ920799，与历史档案里的 BJ830799 不是同一个 symbol，
   跨源并表必须显式做代码映射，见 data/canonical.py 的 alias 处理。
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from twilight.config import IfindConfig, get_settings
from twilight.core.logger import logger
from twilight.data.sources.base import BARS_COLUMNS, INTRADAY_COLUMNS
from twilight.data.sources.symbols import normalize, to_ifind

BRIDGE = Path(__file__).with_name("_ifind_bridge.js")
ONE_DAY = timedelta(days=1)

# 应答正文出现这些话术即代表服务端做了抽样，绝不能再往下游传
TRUNCATION_MARKERS = ("以下为部分数据", "部分数据：", "已截断")
# 100 行是观测到的硬上限。叠加"会多给区间外日期"（实测约 1.4x）的观测，
# 单票单窗口的交易日预算取 60，实测不触发截断。
DAYS_PER_REQUEST = 60
# 收窄重试只按天数二分，12 层足够覆盖 1990 年至今的跨度（2^12 × 60 天）
SPLIT_DEPTH_LIMIT = 12

_EMPTY_TOKENS = {"", "-", "--", "—", "\t", "null", "None", "NaN"}
_UNIT_MULTIPLIERS = {"万亿": 1e12, "千亿": 1e11, "亿": 1e8, "万": 1e4}
# 表头形如 `最高价（单位：元）`，全角/半角括号里的单位说明要先吃掉才能对上我们的列名
_HEADER_UNIT = re.compile(r"（[^）]*）|\([^)]*\)")

# iFinD 中文列名 -> 规范列名
_DAILY_COLUMN_MAP = {
    "证券代码": "symbol",
    "证券简称": "name",
    "日期": "date",
    "开盘价": "open",
    "最高价": "high",
    "最低价": "low",
    "收盘价": "close",
    "前收盘价": "preclose",
    "成交量": "volume",
    "成交额": "amount",
    "换手率": "turn",
    "涨跌幅": "pct_chg",
}
_INTRADAY_COLUMN_MAP = {
    "开盘价": "open",
    "最高价": "high",
    "最低价": "low",
    "收盘价": "close",
    "成交量": "volume",
    "成交额": "amount",
    "换手率": "turn",
    "涨跌幅": "pct_chg",
}
# 高频指标中文名；8 个，服务端上限 10
INTRADAY_INDICATORS = [
    "开盘价",
    "最高价",
    "最低价",
    "收盘价",
    "成交量",
    "成交额",
    "换手率",
    "涨跌幅",
]

# 与 baostock raw 完全同构的日线 schema：tradestatus/is_st 必须是 Int64（可空），
# 否则两个源的分区分列拼不起来，"落盘统一"就成了一句空话。
BARS_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.Utf8,
    "date": pl.Date,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "preclose": pl.Float64,
    "volume": pl.Float64,
    "amount": pl.Float64,
    "turn": pl.Float64,
    "tradestatus": pl.Int64,
    "pct_chg": pl.Float64,
    "is_st": pl.Int64,
}

INTRADAY_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.Utf8,
    "date": pl.Date,
    "datetime": pl.Datetime("us"),
    "interval": pl.Utf8,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "amount": pl.Float64,
    "turn": pl.Float64,
    "pct_chg": pl.Float64,
}


# ─── 异常 ─────────────────────────────────────────────────────────────────────


class IfindError(RuntimeError):
    """iFinD 取数失败的基类。"""


class IfindTransportError(IfindError):
    """进程/网络层失败：可重试。"""


class IfindAPIError(IfindError):
    """服务端返回非成功 code，或应答结构不符合预期。"""


class IfindTruncatedError(IfindError):
    """应答被服务端抽样截断。携带窗口信息，供上层收窄后重试。"""

    def __init__(self, message: str, *, start: date, end: date, rows: int) -> None:
        super().__init__(message)
        self.start = start
        self.end = end
        self.rows = rows


class IfindDateMismatchError(IfindError):
    """返回的交易日与请求目标日不一致（非交易日运行会拿到上一交易日）。"""

    def __init__(self, message: str, *, returned: date) -> None:
        super().__init__(message)
        self.returned = returned


# ─── 传输 ─────────────────────────────────────────────────────────────────────


class RateLimiter:
    """最小间隔限速器。

    iFinD 按权益分档限并发（免费 2/s、个人 5/s、企业 10/s）。本管线是"一次调用一个 node
    进程"的串行模型，按最小间隔节流即可等价满足上限，不需要信号量。
    """

    def __init__(self, per_second: float) -> None:
        self.min_interval = 0.0 if per_second <= 0 else 1.0 / per_second
        self._next_at = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._next_at - now
            self._next_at = max(now, self._next_at) + self.min_interval
        if wait > 0:
            time.sleep(wait)


Transport = Callable[[str, str, dict[str, Any]], dict[str, Any]]


def subprocess_transport(skill_dir: Path, node_bin: str, timeout: int) -> Transport:
    """默认传输：一次性 node 子进程调用 skill 的 call-node.js。"""

    def run(server: str, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        cmd = [node_bin, str(BRIDGE), str(skill_dir), server, tool]
        try:
            proc = subprocess.run(
                cmd,
                input=json.dumps(params, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise IfindTransportError(f"找不到 node 可执行文件 {node_bin!r}: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise IfindTransportError(f"node 桥接超时 {timeout}s: {tool}") from exc
        if proc.returncode != 0:
            raise IfindTransportError(
                f"桥接退出码 {proc.returncode}: {(proc.stderr or '').strip()[:400]}"
            )
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise IfindTransportError(f"桥接输出不是 JSON: {proc.stdout[:200]!r}") from exc

    return run


class IfindClient:
    """iFinD MCP 客户端：限速、重试，并把双层 JSON 信封剥成业务 payload。"""

    def __init__(
        self,
        config: IfindConfig | None = None,
        *,
        transport: Transport | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config or get_settings().data.ifind
        self.transport = transport or subprocess_transport(
            self.config.skill_dir, self.config.node_bin, self.config.request_timeout_seconds
        )
        self.limiter = RateLimiter(self.config.rate_limit_per_second)
        self._sleeper = sleeper

    def call(self, server: str, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        """返回业务 payload：``{"code":1,"msg":"success","data":{...}}``。"""
        last: Exception | None = None
        for attempt in range(1, self.config.retry_attempts + 1):
            self.limiter.acquire()
            try:
                envelope = self.transport(server, tool, params)
            except IfindTransportError as exc:
                last = exc
                logger.warning(
                    f"iFinD 传输失败（第 {attempt}/{self.config.retry_attempts} 次）: {exc}"
                )
                if attempt < self.config.retry_attempts:
                    self._sleeper(2.0 ** (attempt - 1))
                continue
            if envelope.get("ok") is False:
                last = IfindTransportError(f"HTTP 状态 {envelope.get('status_code')}")
                logger.warning(f"iFinD 非 2xx（第 {attempt} 次）: {last}")
                if attempt < self.config.retry_attempts:
                    self._sleeper(2.0 ** (attempt - 1))
                continue
            return self._unwrap(envelope)
        raise IfindTransportError(
            f"iFinD 重试 {self.config.retry_attempts} 次仍失败: {last}"
        ) from last

    def list_tools(self, server: str = "stock") -> list[dict[str, Any]]:
        """当前密钥真实有效的工具清单（该请求不消耗查询权益）。"""
        payload = self.call(server, "__list_tools__", {})
        tools = payload.get("result", {}).get("tools")
        return list(tools or [])

    @staticmethod
    def _unwrap(envelope: dict[str, Any]) -> dict[str, Any]:
        """剥 MCP 信封：``result.content[0].text`` 里再套一层业务 JSON。"""
        result = envelope.get("data", {}).get("result") or {}
        content = result.get("content") or []
        if not content:
            # list_tools 的结果直接挂在 data.result 下，没有 content 包装
            return {"result": result}
        text = content[0].get("text", "")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise IfindAPIError(f"应答正文不是 JSON: {text[:200]!r}") from exc
        if payload.get("code") not in (1, None):
            raise IfindAPIError(
                f"iFinD 业务失败 code={payload.get('code')} msg={payload.get('msg')}"
            )
        return payload


# ─── 应答解析 ─────────────────────────────────────────────────────────────────


def clean_header(raw: str) -> str:
    return _HEADER_UNIT.sub("", raw).strip()


def to_float(cell: str) -> float | None:
    """`12.0581亿` / `383.3098万` / `0.5387` / 空占位 → float | None。

    空占位实测是制表符（非交易日行），必须当缺失而不是当 0：与 baostock 适配器
    "空串一律转 null" 的纪律一致。
    """
    text = (cell or "").strip().strip('"')
    if text in _EMPTY_TOKENS:
        return None
    text = text.replace(",", "").replace("%", "")
    for unit, mult in _UNIT_MULTIPLIERS.items():
        if text.endswith(unit):
            mantissa = text[: -len(unit)]
            try:
                return float(mantissa) * mult
            except ValueError:
                return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_markdown_table(answer: str) -> tuple[list[str], list[list[str]]]:
    """把 ``get_stock_performance`` 的 markdown 表拆成 (headers, rows)。

    实测表头列序不稳定（同一批指标两次请求，最高/最低/开盘列位置会变），
    所以下游一律按列名取值，绝不按位置。
    """
    lines = [ln for ln in answer.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return [], []
    header = [clean_header(c) for c in lines[0].strip().strip("|").split("|")]
    rows: list[list[str]] = []
    for line in lines[2:]:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and set("".join(cells)) == {"-"}:
            continue
        rows.append(cells)
    return header, rows


def is_truncated(answer: str) -> bool:
    return any(marker in answer for marker in TRUNCATION_MARKERS)


def parse_yyyymmdd(text: str) -> date | None:
    text = (text or "").strip().strip('"')
    if text in _EMPTY_TOKENS:
        return None
    compact = text.replace("-", "").replace("/", "")[:8]
    try:
        return datetime.strptime(compact, "%Y%m%d").date()
    except ValueError:
        return None


def parse_stamp(text: str) -> datetime | None:
    """`2026-11-04 10:30` / `2026-11-04 10:30:00` → datetime。"""
    text = (text or "").strip().strip('"')
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


# ─── 日线源 ───────────────────────────────────────────────────────────────────


class IfindDailySource:
    """iFinD 日线适配器，满足 ``BarsSource`` 协议，可直接交给现有 BarsBackfill/BarsUpdater。

    只保证一件事：**取到的行是完整行**。窗口按交易日历切到 60 个交易日以内，
    仍被抽样截断就按天数二分重试，到底还截断就抛错让作业登记失败——绝不落抽样数据。

    tradestatus / is_st 这两列 iFinD 的日频应答里没有，显式置 null（类型仍是 Int64），
    由 canonical 层带 ``_source`` 溯源。
    """

    name = "ifind"

    def __init__(
        self,
        client: IfindClient | None = None,
        *,
        calendar_source: Any | None = None,
        universe_query: str = "",
        days_per_request: int = DAYS_PER_REQUEST,
    ) -> None:
        self.client = client or IfindClient()
        self._calendar_source = calendar_source
        self._calendar: list[date] = []
        self._calendar_span: tuple[date, date] | None = None
        self.universe_query = universe_query
        self.days_per_request = days_per_request

    def fetch_calendar(self, start: date, end: date) -> list[date]:
        """iFinD MCP 没有日历工具，复用 baostock（一次区间请求）。"""
        if self._calendar_source is None:
            from twilight.data.sources.baostock import BaostockSource

            with BaostockSource() as bs:
                days = bs.fetch_calendar(start, end)
        else:
            days = self._calendar_source.fetch_calendar(start, end)
        self._remember_calendar(start, end, days)
        return days

    def _remember_calendar(self, start: date, end: date, days: Sequence[date]) -> None:
        if self._calendar_span is None:
            self._calendar, self._calendar_span = sorted(days), (start, end)
            return
        lo, hi = self._calendar_span
        if start < lo or end > hi:
            self._calendar, self._calendar_span = sorted(days), (start, end)

    def _trading_days(self, start: date, end: date) -> list[date]:
        if (
            self._calendar_span is None
            or start < self._calendar_span[0]
            or end > self._calendar_span[1]
        ):
            return self.fetch_calendar(start, end)
        return [d for d in self._calendar if start <= d <= end]

    def query(self, symbol: str, start: date, end: date) -> str:
        """自然语言问句。日期必须写绝对区间：工具 schema 明确要求避免动态相对日期。"""
        fields = "开盘价、最高价、最低价、收盘价、前收盘价、成交量、成交额、换手率、涨跌幅"
        return f"{to_ifind(symbol)} {start:%Y%m%d}-{end:%Y%m%d} 的{fields}"

    def fetch_bars(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        if start > end:
            raise ValueError(f"区间反了: {start} > {end}")
        days = self._trading_days(start, end)
        spans: list[tuple[date, date]]
        if days:
            step = self.days_per_request
            chunks = [days[i : i + step] for i in range(0, len(days), step)]
            spans = [(c[0], c[-1]) for c in chunks]
        else:
            # 日历拿不到时不能退化成"整段一次请求"——那正好是最容易触发 100 行抽样的形态
            spans = [(start, end)]
        frames = [self._fetch_guarded(symbol, s, e, 0) for s, e in spans]
        flat = [f for group in frames for f in group]
        if not flat:
            return pl.DataFrame(schema=BARS_SCHEMA)
        df = pl.concat(flat)
        if days:
            # 反过滤：实测会返回区间外日期，以及非交易日的占位行（收盘价被前值填充、其余留空）
            df = df.filter(pl.col("date").is_in(days))
        return df.unique(subset=["date"], keep="first").sort("date").select(BARS_COLUMNS)

    def _fetch_guarded(
        self, symbol: str, start: date, end: date, depth: int
    ) -> list[pl.DataFrame]:
        try:
            return [self._fetch_once(symbol, start, end)]
        except IfindTruncatedError:
            if depth >= SPLIT_DEPTH_LIMIT or start >= end:
                raise
            mid = start + (end - start) // 2
            logger.info(f"iFinD 应答截断，二分收窄 {symbol} {start}~{end} -> {start}~{mid}")
            return self._fetch_guarded(
                symbol, start, mid, depth + 1
            ) + self._fetch_guarded(symbol, mid + ONE_DAY, end, depth + 1)

    def _fetch_once(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        payload = self.client.call(
            "stock", "get_stock_performance", {"query": self.query(symbol, start, end)}
        )
        answer = payload.get("data", {}).get("answer", "") or ""
        header, rows = parse_markdown_table(answer)
        if is_truncated(answer):
            raise IfindTruncatedError(
                f"iFinD 应答被抽样截断: {symbol} {start}~{end} 返回 {len(rows)} 行",
                start=start,
                end=end,
                rows=len(rows),
            )
        records = self._to_records(symbol, header, rows)
        if not records:
            return pl.DataFrame(schema=BARS_SCHEMA)
        return pl.DataFrame(records, schema=BARS_SCHEMA)

    def _to_records(
        self, symbol: str, header: list[str], rows: list[list[str]]
    ) -> list[dict[str, Any]]:
        idx = {name: i for i, name in enumerate(header)}

        def cell(cn: str, row: list[str]) -> str:
            i = idx.get(cn)
            return row[i] if i is not None and i < len(row) else ""

        out: list[dict[str, Any]] = []
        for row in rows:
            day = parse_yyyymmdd(cell("日期", row))
            close = to_float(cell("收盘价", row))
            if day is None or close is None:
                continue
            record: dict[str, Any] = {
                "symbol": normalize(cell("证券代码", row) or symbol),
                "date": day,
                "open": to_float(cell("开盘价", row)),
                "high": to_float(cell("最高价", row)),
                "low": to_float(cell("最低价", row)),
                "close": close,
                "preclose": to_float(cell("前收盘价", row)),
                "volume": to_float(cell("成交量", row)),
                "amount": to_float(cell("成交额", row)),
                "turn": to_float(cell("换手率", row)),
                "tradestatus": None,
                "pct_chg": to_float(cell("涨跌幅", row)),
                "is_st": None,
            }
            # 非交易日占位行：只有收盘价（前值填充），开高低量额全空 —— 不是成交事实
            if all(record[c] is None for c in ("open", "high", "low", "volume")):
                continue
            out.append(record)
        return out

    def fetch_instruments(
        self, *, listed_only: bool = False, as_of: date | None = None
    ) -> pl.DataFrame:
        """iFinD 没有"全市场证券主档"工具，只能靠智能选股的自然语言清单。

        ipo_date/out_date 该工具给不了，置 null，status 统一记 "L"。这份清单是文本解析
        结果，建议先落成票号文件再用 ``--symbols``，不要当主档长期依赖。
        listed_only 对 iFinD 无意义（给不出 out_date），参数只为满足取数源契约。
        """
        if not self.universe_query:
            raise NotImplementedError(
                "iFinD 无证券主档工具；请传 --symbols 票号文件，或配置 universe_query 走智能选股"
            )
        payload = self.client.call("stock", "search_stocks", {"query": self.universe_query})
        text = json.dumps(payload, ensure_ascii=False)
        codes = re.findall(r"\b\d{6}\.(?:BJ|SZ|SH)\b", text, flags=re.I)
        symbols = sorted({normalize(c) for c in codes})
        if not symbols:
            raise IfindAPIError(f"智能选股应答里解析不到证券代码: {text[:300]}")
        logger.info(f"iFinD 选股清单: {len(symbols)} 只（query={self.universe_query!r}）")
        return pl.DataFrame(
            {
                "symbol": symbols,
                "name": pl.Series([None] * len(symbols), dtype=pl.Utf8),
                "ipo_date": pl.Series([None] * len(symbols), dtype=pl.Date),
                "out_date": pl.Series([None] * len(symbols), dtype=pl.Date),
                "status": ["L"] * len(symbols),
            }
        )


# ─── 日内定周期线源 ───────────────────────────────────────────────────────────


class IfindHourlySource:
    """iFinD 日内定周期线适配器（默认 60 分钟）。

    边界是硬的：``stock_highfreq_quotes`` 没有日期参数、只返回当前交易日，所以这里不接
    start/end，只提供 ``fetch_intraday(symbols)``，由捕获作业按交易日累积。

    时间口径：实测 60 分钟线是**右标**（09:30-10:30 这根标 10:30），所以 ``datetime`` 存
    bar 右端时刻，``date`` 是 bar 所属交易日。iFinD 的 1 分钟线是左标（09:30 起），将来
    若要接更细周期，必须在进这一列之前先归一到右标，不能把两种标签混进同一列。

    盘中 bar 是 provisional：实测 11:25 取到的 11:30 bar close=1469.67，11:27 再取变成
    1467.25 —— 所以捕获必须放在收盘后，且合并语义要"新行胜出"（见 data/hourly.py）。
    """

    name = "ifind"

    def __init__(self, client: IfindClient | None = None, *, interval: int | None = None) -> None:
        self.client = client or IfindClient()
        self.interval = interval or self.client.config.highfreq_interval_minutes
        self.max_symbols = self.client.config.highfreq_max_symbols
        self.indicators = list(INTRADAY_INDICATORS)

    def batches(self, symbols: Sequence[str]) -> list[list[str]]:
        """按服务端硬上限切批（symbols ≤10），去重并保持稳定顺序。"""
        if self.max_symbols <= 0:
            raise ValueError("highfreq_max_symbols 必须为正")
        uniq = list(dict.fromkeys(normalize(s) for s in symbols))
        return [uniq[i : i + self.max_symbols] for i in range(0, len(uniq), self.max_symbols)]

    def fetch_intraday(self, symbols: Sequence[str]) -> pl.DataFrame:
        if len(symbols) > self.max_symbols:
            raise ValueError(f"单次请求上限 {self.max_symbols} 只，收到 {len(symbols)} 只")
        payload = self.client.call(
            "stock",
            "stock_highfreq_quotes",
            {
                "symbols": ",".join(to_ifind(s) for s in symbols),
                "indicators": ",".join(self.indicators),
                "data_mode": "highfreq",
                "interval": self.interval,
            },
        )
        tables = payload.get("data", {}).get("tables") or []
        frame = frames_from_tables(tables, self.interval)
        logger.debug(f"iFinD {self.interval}m: 请求 {len(symbols)} 只, 返回 {frame.height} 行")
        return frame

    def fetch_bars(self, *args: Any, **kwargs: Any) -> pl.DataFrame:
        raise NotImplementedError(
            "日内源按票取数没有意义（一次请求即覆盖整批票的当日全部 bar）；"
            "请用 fetch_intraday，日线契约见 IfindDailySource"
        )


def frames_from_tables(tables: list[list[str]], interval: int) -> pl.DataFrame:
    if len(tables) < 2:
        return pl.DataFrame(schema=INTRADAY_SCHEMA)
    header = [clean_header(c) for c in tables[0]]
    idx = {name: i for i, name in enumerate(header)}
    for required in ("证券代码", "time"):
        if required not in idx:
            raise IfindAPIError(f"高频应答缺列 {required!r}，实际表头: {header}")
    records: list[dict[str, Any]] = []
    for row in tables[1:]:
        stamp = parse_stamp(row[idx["time"]])
        if stamp is None:
            logger.warning(f"iFinD 高频应答时间戳无法解析: {row!r}")
            continue
        rec: dict[str, Any] = {
            "symbol": normalize(row[idx["证券代码"]]),
            "date": stamp.date(),
            "datetime": stamp,
            "interval": f"{interval}m",
        }
        for cn, col in _INTRADAY_COLUMN_MAP.items():
            i = idx.get(cn)
            rec[col] = to_float(row[i]) if i is not None and i < len(row) else None
        records.append(rec)
    if not records:
        return pl.DataFrame(schema=INTRADAY_SCHEMA)
    return (
        pl.DataFrame(records, schema=INTRADAY_SCHEMA)
        .select(INTRADAY_COLUMNS)
        .sort(["symbol", "datetime"])
    )


def expected_bar_times(interval: int) -> list[str]:
    """A 股连续竞价时段内，某个 bar 周期应有的右端时刻。

    用来判定"这批票今天到底该有几根 bar"，进而区分源侧真停牌和请求被吞。
    时段：09:30-11:30、13:00-15:00（各 120 分钟）。
    """
    if interval <= 0 or 120 % interval:
        raise ValueError(
            f"interval={interval} 无法整除单节 120 分钟，bar 会跨节，需单独定义口径"
        )
    times: list[str] = []
    for session_start, session_end in (("09:30", "11:30"), ("13:00", "15:00")):
        h0, m0 = (int(x) for x in session_start.split(":"))
        h1, m1 = (int(x) for x in session_end.split(":"))
        t, stop = h0 * 60 + m0, h1 * 60 + m1
        while t + interval <= stop:
            t += interval
            times.append(f"{t // 60:02d}:{t % 60:02d}")
    return times
