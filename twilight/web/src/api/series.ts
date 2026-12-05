import type { RangeKey, SeriesPack } from '@/types/series';

const MOCK = import.meta.env.VITE_USE_MOCK === '1';

const NAMES: Record<string, string> = {
  '600519.SH': '贵州茅台',
  '000001.SZ': '平安银行',
  '510300.SH': '沪深300ETF',
};

function seeded(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0xffffffff;
  };
}

function tradingDates(years: number): string[] {
  const out: string[] = [];
  const end = new Date();
  const start = new Date(end);
  start.setFullYear(start.getFullYear() - years);
  for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    const dow = d.getDay();
    if (dow === 0 || dow === 6) continue;
    out.push(d.toISOString().slice(0, 10));
  }
  return out;
}

/** 确定性 mock：同一 code/range 永远产出同一序列，字段形状与后端契约一致。 */
export function mockPack(code: string, range: RangeKey): SeriesPack {
  const years = Number(range[0]);
  const dates = tradingDates(years);
  const rnd = seeded(
    [...code].reduce((a, c) => a * 31 + c.charCodeAt(0), 7) + years,
  );
  let nav = 1;
  const navs: number[] = [];
  const rets: number[] = [];
  let prev = 1;
  for (let i = 0; i < dates.length; i++) {
    const drift = (rnd() - 0.48) * 0.02;
    nav = Math.max(0.2, nav * (1 + drift));
    navs.push(Number(nav.toFixed(4)));
    rets.push(Number((nav / prev - 1).toFixed(6)));
    prev = nav;
  }
  const factor = (period: number, scale: number) => {
    const out: (number | null)[] = [];
    let acc = 0;
    for (let i = 0; i < dates.length; i++) {
      acc = acc * (1 - 1 / period) + Math.abs(rets[i]) * (1 / period);
      out.push(Number((Math.sqrt(acc) * Math.sqrt(252) * scale).toFixed(6)));
    }
    return out;
  };
  return {
    code,
    name: NAMES[code] ?? code,
    start: dates[0],
    end: dates[dates.length - 1],
    dates,
    nav: navs,
    ret: rets,
    factors: {
      vol_20d: factor(20, 1),
      turnover: dates.map((_, i) => Number((0.2 + 0.15 * Math.sin(i / 40)).toFixed(6))),
    },
  };
}

export async function getSeries(code: string, range: RangeKey): Promise<SeriesPack> {
  if (MOCK) return mockPack(code, range);
  const { api } = await import('./client');
  const { data } = await api.get<SeriesPack>(`/series/${encodeURIComponent(code)}`, {
    params: { range },
  });
  return data;
}
