import type { Health, MonthlyRow, ProductsResponse, SeriesBundle } from '../src/types/series';

/**
 * 测试夹具：确定性合成 SeriesBundle（不依赖 src/mocks，字段口径与 v3 契约一致）。
 * 同时充当 api 调用计数器所在模块，供 vi.mock 工厂与用例共享同一实例。
 */

export const apiCalls = {
  products: 0,
  series: 0,
  health: 0,
  seriesByCode: new Map<string, number>(),
};

export function resetApiCalls(): void {
  apiCalls.products = 0;
  apiCalls.health = 0;
  apiCalls.series = 0;
  apiCalls.seriesByCode.clear();
}

export function seriesCallCount(code?: string): number {
  if (code === undefined) return apiCalls.series;
  return apiCalls.seriesByCode.get(code) ?? 0;
}

const DAY_MS = 86_400_000;
const CONTRACT = { version: '3', sha: '7a4f22e5f9d2' };
export const DATA_AS_OF = '2026-12-03';
/** 夹具轴：2021-12-06 起 261 个周频点（末点 2026-11-27），形态对齐 src/mocks/data.ts。 */
export const AXIS_START_MS = Date.UTC(2021, 11, 6);
export const AXIS_POINTS = 261;

function iso(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** 周频日期轴：起点 2021-12-06，步长 7 天。 */
export function weeklyDates(count = AXIS_POINTS, startMs = AXIS_START_MS): string[] {
  return Array.from({ length: count }, (_, i) => iso(startMs + i * 7 * DAY_MS));
}

export interface BundleOverrides {
  name?: string;
  dates?: string[];
  cumulativeNav?: (number | null)[];
  drawdown?: (number | null)[];
  monthly?: MonthlyRow[];
  annual?: { linear: number | null; compound: number | null };
  status?: SeriesBundle['status'];
}

/** 线性上行的净值包：cum = 1 + 0.01i，回撤 = -0.001i（i=5 处额外 -0.08 形成极值）。 */
export function makeBundle(code: string, overrides: BundleOverrides = {}): SeriesBundle {
  const dates = overrides.dates ?? weeklyDates();
  const n = dates.length;
  const cumulativeNav = overrides.cumulativeNav ?? Array.from({ length: n }, (_, i) => 1 + 0.01 * i);
  const drawdown =
    overrides.drawdown ?? Array.from({ length: n }, (_, i) => (i === 5 ? -0.08 : -0.001 * i));
  const ret: (number | null)[] = cumulativeNav.map((v, i) =>
    i === 0 || v === null ? null : 0.01 / (1 + 0.01 * (i - 1)),
  );
  const monthly = overrides.monthly ?? makeMonthly(dates);
  return {
    code,
    name: overrides.name ?? `产品${code}`,
    start: dates[0] ?? null,
    end: dates[n - 1] ?? null,
    status: overrides.status ?? 'ok',
    dates,
    unit_nav: cumulativeNav.map((v) => (v === null ? null : Number((v / 1.05).toFixed(4)))),
    cumulative_nav: cumulativeNav,
    ret,
    drawdown,
    monthly,
    annual: overrides.annual ?? { linear: 0.6712, compound: 0.7326 },
    contract: CONTRACT,
    result: {
      result_id: `res_${code.toLowerCase()}`,
      source_rev: { 'fund/net_values': n },
      formula_version: 'f1',
      engine: 'quantstats',
      engine_version: '0.0.81',
    },
    data_as_of: DATA_AS_OF,
  };
}

/** 由周频收益推月度矩阵（仅测试夹具用，前端渲染不参与计算）。 */
export function makeMonthly(dates: readonly string[]): MonthlyRow[] {
  const years = [...new Set(dates.map((d) => Number(d.slice(0, 4))))].sort((a, b) => a - b);
  return years.map((year) => {
    const returns: (number | null)[] = new Array<(number | null)>(12).fill(null);
    let total = 1;
    let seen = 0;
    dates.forEach((d, i) => {
      if (Number(d.slice(0, 4)) !== year) return;
      const m = Number(d.slice(5, 7)) - 1;
      const v = 0.001 * (i + 1);
      returns[m] = returns[m] === null ? v : (returns[m] as number) + v;
      total *= 1 + v;
      seen += 1;
    });
    return { year, returns, annual_total: seen >= 2 ? total - 1 : null };
  });
}

export function makeProducts(codes: readonly string[]): ProductsResponse {
  return {
    data_as_of: DATA_AS_OF,
    contract: CONTRACT,
    count: codes.length,
    items: codes.map((product_code, i) => ({
      product_code,
      product_name: `产品${product_code}`,
      product_type: i % 2 === 0 ? '固定收益类' : '权益类',
      nav_first_date: weeklyDates(1)[0] as string,
      latest_nav_date: DATA_AS_OF,
      nav_row_count: AXIS_POINTS,
    })),
  };
}

export function makeHealth(): Health {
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

/** 测试用产品码（24 只，覆盖 LRU 上限 20）。 */
export const FIXTURE_CODES: string[] = Array.from({ length: 24 }, (_, i) => `P${String(i).padStart(2, '0')}`);
