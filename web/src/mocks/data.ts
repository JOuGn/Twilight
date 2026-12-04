import type {
  BundleStatus,
  ContractRef,
  Health,
  MonthlyRow,
  ProductsResponse,
  RangeKey,
  ResultRef,
  SeriesBundle,
} from '../types/series';

/**
 * 确定性合成 mock（形态源自 F:\Code\DataHub\contracts\fixtures\*.json，字段与该处契约逐字一致）。
 * 无 Math.random：PRNG 按产品播种，同一代码同一 range 恒得同一份数据（可回归、可截图对比）。
 * 覆盖路径：
 *   - 7 只 ok 产品 × 约 5 年周频（2021-12-06→2026-12-03，261 点），含离散 null 缺口与整段断供；
 *   - M000099999 单点新设产品 → status 'insufficient'（空数组，result null，照 series_insufficient.json）；
 *   - 未登记代码 → status 'unknown_product'（部分成功语义，不抛异常）。
 */

const CONTRACT: ContractRef = { version: '3', sha: '7a4f22e5f9d2' };
const DATA_AS_OF = '2026-12-03';
const DAY = 86_400_000;
const WINDOW_START_MS = Date.UTC(2021, 11, 6);
const WINDOW_END_MS = Date.UTC(2026, 11, 3);

/** 未知产品码（走 unknown_product 分支）。 */
export const UNKNOWN_CODE = 'M999999999';
/** 单点新设产品码（走 insufficient 分支）。 */
export const INSUFFICIENT_CODE = 'M000099999';

interface ProductSpec {
  code: string;
  name: string;
  type: string;
  /** 年化漂移/年化波动（小数）。 */
  drift: number;
  vol: number;
  /** 起始累计净值与单位净值（仅展示，不参与指标推断，口径 U4）。 */
  cumBase: number;
  unitBase: number;
  /** 每 n 周缺失一个估值点（undefined = 无缺口）。 */
  gapEvery?: number;
  /** 连续断供的索引区间（闭区间）。 */
  blackout?: [number, number];
  seed: number;
}

const SPECS: ProductSpec[] = [
  { code: 'M000014211', name: '陆享稳健一号', type: '固定收益类', drift: 0.052, vol: 0.014, cumBase: 1.4234, unitBase: 1.0234, gapEvery: 17, seed: 101 },
  { code: 'M000014212', name: '陆享稳健二号', type: '固定收益类', drift: 0.047, vol: 0.018, cumBase: 1.1876, unitBase: 1.0187, seed: 202 },
  { code: 'M000015873', name: '陆享固收增强三号', type: '固定收益类', drift: 0.061, vol: 0.032, cumBase: 1.3021, unitBase: 1.0312, gapEvery: 23, seed: 303 },
  { code: 'M000017024', name: '陆享平衡配置一号', type: '混合类', drift: 0.078, vol: 0.071, cumBase: 1.5544, unitBase: 1.0554, blackout: [118, 121], seed: 404 },
  { code: 'M000018365', name: '陆享量化中性一号', type: '混合类', drift: 0.066, vol: 0.026, cumBase: 1.241, unitBase: 1.0241, gapEvery: 29, seed: 505 },
  { code: 'M000019876', name: '陆享进取成长一号', type: '权益类', drift: 0.112, vol: 0.163, cumBase: 1.8823, unitBase: 1.0882, gapEvery: 31, seed: 606 },
  { code: 'M000021002', name: '陆享精选股票二号', type: '权益类', drift: 0.095, vol: 0.204, cumBase: 1.0967, unitBase: 1.0967, blackout: [200, 205], seed: 707 },
  { code: INSUFFICIENT_CODE, name: '示例新设产品', type: '固定收益类', drift: 0, vol: 0, cumBase: 1, unitBase: 1, seed: 808 },
];

/** 首个可展示产品（DashboardView 骨架默认选中）。 */
export const DEFAULT_CODE = SPECS[0].code;

function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Box-Muller：同一 PRNG 序列下可复现的正态抽样。 */
function gauss(rnd: () => number): number {
  const u1 = Math.max(rnd(), 1e-12);
  const u2 = rnd();
  return Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2);
}

function hex32(rnd: () => number): string {
  let out = '';
  for (let i = 0; i < 32; i += 1) out += Math.floor(rnd() * 16).toString(16);
  return out;
}

const round = (v: number, d = 6): number => Number(v.toFixed(d));

function toISODate(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** 周频日期轴：WINDOW_START 起每 7 天，严格升序、无重复。 */
function weeklyDates(): string[] {
  const out: string[] = [];
  for (let ms = WINDOW_START_MS; ms <= WINDOW_END_MS; ms += 7 * DAY) out.push(toISODate(ms));
  return out;
}

interface SynthRow {
  unit: number | null;
  cum: number | null;
  /** 区间收益率（小数）；基日与缺口为 null。 */
  ret: number | null;
}

/** 沿全窗口合成净值：缺失点只留 null，禁止补 0。 */
function synthWeekly(spec: ProductSpec, dates: string[]): SynthRow[] {
  const rnd = mulberry32(spec.seed);
  const weeklyMean = spec.drift / 52;
  const weeklySd = spec.vol / Math.sqrt(52);
  const rows: SynthRow[] = [];
  let cum = spec.cumBase;
  let unit = spec.unitBase;
  dates.forEach((_date, i) => {
    const r = weeklyMean + weeklySd * gauss(rnd);
    const gapByStep = spec.gapEvery !== undefined && i % spec.gapEvery === spec.gapEvery - 1;
    const gapByBlackout =
      spec.blackout !== undefined && i >= spec.blackout[0] && i <= spec.blackout[1];
    if (i === 0) {
      rows.push({ unit, cum, ret: null });
      return;
    }
    cum = cum * (1 + r);
    unit = unit * (1 + r);
    if (gapByStep || gapByBlackout) {
      rows.push({ unit: null, cum: null, ret: null });
      return;
    }
    rows.push({ unit: round(unit, 4), cum: round(cum, 4), ret: round(r) });
  });
  return rows;
}

/** 回撤：峰值只由有效点抬升；无效点为 null。 */
function buildDrawdown(cum: (number | null)[]): (number | null)[] {
  let peak = Number.NEGATIVE_INFINITY;
  return cum.map((v) => {
    if (v === null) return null;
    if (v > peak) peak = v;
    return round(v / peak - 1);
  });
}

/** 月度矩阵：returns 恒 12 项；空月/无前期基准 = null；annual_total 有效点不足 2 → null。 */
function buildMonthly(dates: string[], ret: (number | null)[]): MonthlyRow[] {
  const indexByYear = new Map<number, number[]>();
  dates.forEach((d, i) => {
    const y = Number(d.slice(0, 4));
    const list = indexByYear.get(y);
    if (list) list.push(i);
    else indexByYear.set(y, [i]);
  });

  const years = [...indexByYear.keys()].sort((a, b) => a - b);
  return years.map((year) => {
    // 月内多点按 Π(1+r) 复合；monthSeen 区分「真实 0%」与「整月无有效点（null）」。
    const monthFactors = new Array<number>(12).fill(1);
    const monthSeen = new Array<boolean>(12).fill(false);
    let validPoints = 0;
    let yearFactor = 1;
    for (const i of indexByYear.get(year) ?? []) {
      const r = ret[i];
      if (r === null) continue;
      validPoints += 1;
      yearFactor *= 1 + r;
      const month = Number(dates[i].slice(5, 7)) - 1;
      monthFactors[month] *= 1 + r;
      monthSeen[month] = true;
    }
    const returns: (number | null)[] = monthFactors.map((f, m) =>
      monthSeen[m] ? round(f - 1) : null,
    );
    return {
      year,
      returns,
      annual_total: validPoints < 2 ? null : round(yearFactor - 1),
    };
  });
}

/** 双年化：d = 实际收益天数（首末有效点）。 */
function buildAnnual(dates: string[], cum: (number | null)[]): { linear: number | null; compound: number | null } {
  let firstIdx = -1;
  let lastIdx = -1;
  cum.forEach((v, i) => {
    if (v === null) return;
    if (firstIdx < 0) firstIdx = i;
    lastIdx = i;
  });
  if (firstIdx < 0 || lastIdx <= firstIdx) return { linear: null, compound: null };
  const r = (cum[lastIdx] as number) / (cum[firstIdx] as number) - 1;
  const d = (Date.parse(dates[lastIdx]) - Date.parse(dates[firstIdx])) / DAY;
  if (d <= 0) return { linear: null, compound: null };
  return { linear: round(r * (365 / d), 4), compound: round(Math.pow(1 + r, 365 / d) - 1, 4) };
}

function buildResult(spec: ProductSpec, rowCount: number): ResultRef {
  const rnd = mulberry32(spec.seed * 7919);
  return {
    result_id: `res_${hex32(rnd)}`,
    source_rev: { 'fund/net_values': 120 + rowCount, 'fund/products': 45 },
    formula_version: 'f1',
    engine: 'quantstats',
    engine_version: '0.0.81',
  };
}

function rangeStartMs(range: RangeKey): number {
  const end = new Date(WINDOW_END_MS);
  switch (range) {
    case '1y':
      return Date.UTC(end.getUTCFullYear() - 1, end.getUTCMonth(), end.getUTCDate());
    case '3y':
      return Date.UTC(end.getUTCFullYear() - 3, end.getUTCMonth(), end.getUTCDate());
    case 'ytd':
      return Date.UTC(end.getUTCFullYear(), 0, 1);
    case '5y':
    default:
      return WINDOW_START_MS;
  }
}

function emptyBundle(code: string, name: string, status: BundleStatus): SeriesBundle {
  return {
    code,
    name,
    start: null,
    end: null,
    status,
    dates: [],
    unit_nav: [],
    cumulative_nav: [],
    ret: [],
    drawdown: [],
    monthly: [],
    annual: { linear: null, compound: null },
    contract: CONTRACT,
    result: null,
    data_as_of: DATA_AS_OF,
  };
}

/** 单只产品的完整数据包。 */
export function buildBundle(code: string, range: RangeKey = '5y'): SeriesBundle {
  const spec = SPECS.find((s) => s.code === code);
  if (!spec) return emptyBundle(code, '未知产品', 'unknown_product');
  if (code === INSUFFICIENT_CODE) return emptyBundle(code, spec.name, 'insufficient');

  const allDates = weeklyDates();
  const rows = synthWeekly(spec, allDates);
  const from = rangeStartMs(range);
  const offset = allDates.findIndex((d) => Date.parse(d) >= from);
  const start = offset < 0 ? allDates.length - 1 : offset;

  const dates = allDates.slice(start);
  const sliced = rows.slice(start);
  const unit_nav = sliced.map((r) => r.unit);
  const cumulative_nav = sliced.map((r) => r.cum);
  const ret: (number | null)[] = sliced.map((r) => r.ret);
  ret[0] = null; // 基日无前期基准（照 series_ok.json 形态）

  return {
    code: spec.code,
    name: spec.name,
    start: dates[0] ?? null,
    end: dates[dates.length - 1] ?? null,
    status: 'ok',
    dates,
    unit_nav,
    cumulative_nav,
    ret,
    drawdown: buildDrawdown(cumulative_nav),
    monthly: buildMonthly(dates, ret),
    annual: buildAnnual(dates, cumulative_nav),
    contract: CONTRACT,
    result: buildResult(spec, dates.length),
    data_as_of: DATA_AS_OF,
  };
}

/** GET /api/v1/fund/products 的 mock（支持 q 模糊匹配与 limit 上限）。 */
export function buildProducts(q?: string, limit = 50): ProductsResponse {
  const allDates = weeklyDates();
  const needle = q?.trim().toLowerCase() ?? '';
  const items = SPECS.filter(
    (s) => !needle || s.code.toLowerCase().includes(needle) || s.name.toLowerCase().includes(needle),
  ).map((s) => {
    const single = s.code === INSUFFICIENT_CODE;
    const first = single ? '2026-11-28' : allDates[0];
    const latest = single ? '2026-11-28' : allDates[allDates.length - 1];
    return {
      product_code: s.code,
      product_name: s.name,
      product_type: s.type,
      nav_first_date: first,
      latest_nav_date: latest,
      nav_row_count: single ? 1 : allDates.length,
    };
  });
  const capped = items.slice(0, Math.min(Math.max(limit, 1), 200));
  return { data_as_of: DATA_AS_OF, contract: CONTRACT, count: capped.length, items: capped };
}

/** GET /api/v1/fund/health 的 mock。 */
export function buildHealth(): Health {
  return {
    status: 'ok',
    db_reachable: true,
    data_as_of: DATA_AS_OF,
    nav_row_count: 264_037,
    contract: CONTRACT,
    engine: 'quantstats',
    engine_version: '0.0.81',
    source: 'fund',
  };
}

/** 全量产品码（测试与遍历用）。 */
export const MOCK_CODES: string[] = SPECS.map((s) => s.code);
