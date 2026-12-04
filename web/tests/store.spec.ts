import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createPinia, setActivePinia } from 'pinia';

/**
 * store 与「零请求」验收主战场：api 层被整体替换成计数器，
 * 任何一次网络调用都会体现在 apiCalls 上（用例直接断言计数）。
 */
vi.mock('../src/api/series', async () => {
  const helpers = await import('./helpers');
  return {
    USE_MOCK: true,
    DEFAULT_RANGE: '5y',
    getProducts: async () => {
      helpers.apiCalls.products += 1;
      return helpers.makeProducts(helpers.FIXTURE_CODES);
    },
    getSeriesBundle: async (code: string) => {
      helpers.apiCalls.series += 1;
      helpers.apiCalls.seriesByCode.set(code, (helpers.apiCalls.seriesByCode.get(code) ?? 0) + 1);
      return helpers.makeBundle(code);
    },
    getHealth: async () => {
      helpers.apiCalls.health += 1;
      return helpers.makeHealth();
    },
  };
});

import { FIXTURE_CODES, apiCalls, makeBundle, resetApiCalls, seriesCallCount, weeklyDates } from './helpers';
import {
  CACHE_LIMIT,
  cumReturnNormalized,
  productWindowBounds,
  tryToggleSelection,
  useSeriesStore,
  windowMetricsOf,
} from '../src/stores/series';

beforeEach(() => {
  setActivePinia(createPinia());
  resetApiCalls();
});

describe('缓存与零请求（规格书 §5）', () => {
  it('首次选中只发一次 series 请求', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    expect(seriesCallCount(FIXTURE_CODES[0] as string)).toBe(1);
    expect(store.cacheSize).toBe(1);
  });

  it('切回已缓存产品零请求', async () => {
    const store = useSeriesStore();
    const [a, b] = [FIXTURE_CODES[0] as string, FIXTURE_CODES[1] as string];
    await store.setSelectedCodes([a, b]);
    const before = apiCalls.series;
    await store.setSelectedCodes([b]);
    await store.setSelectedCodes([a, b]);
    await store.loadBundle(a);
    await store.loadBundle(b);
    expect(apiCalls.series).toBe(before);
  });

  it('时间预设切换零请求', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    const before = apiCalls.series + apiCalls.products + apiCalls.health;
    for (const key of ['ytd', 'from-2025', 'last-3y', 'last-1y', 'last-6m'] as const) {
      store.applyPreset(key);
      expect(store.windowFrom).not.toBeNull();
    }
    store.setWindowDates('2025-03-01', '2026-02-28');
    store.setWindowPercent(20, 80);
    expect(apiCalls.series + apiCalls.products + apiCalls.health).toBe(before);
  });

  it('年化模式切换零请求', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    const before = apiCalls.series;
    store.setAnnualMode('compound');
    store.setAnnualMode('linear');
    expect(apiCalls.series).toBe(before);
    expect(store.annualMode).toBe('linear');
  });

  it('LRU 上限 20，超限剔除最旧', async () => {
    const store = useSeriesStore();
    for (const code of FIXTURE_CODES) await store.loadBundle(code);
    expect(FIXTURE_CODES.length).toBeGreaterThan(CACHE_LIMIT);
    expect(store.cacheSize).toBe(CACHE_LIMIT);
    expect(store.has(FIXTURE_CODES[0] as string)).toBe(false);
    expect(store.has(FIXTURE_CODES[FIXTURE_CODES.length - 1] as string)).toBe(true);
  });

  it('命中缓存刷新 LRU 序且不重发请求', async () => {
    const store = useSeriesStore();
    const first20 = FIXTURE_CODES.slice(0, CACHE_LIMIT);
    for (const code of first20) await store.loadBundle(code);
    const head = first20[0] as string;
    await store.loadBundle(head);
    expect(seriesCallCount(head)).toBe(1);
    await store.loadBundle(FIXTURE_CODES[CACHE_LIMIT] as string);
    expect(store.cacheSize).toBe(CACHE_LIMIT);
    expect(store.has(head)).toBe(true);
    expect(store.has(first20[1] as string)).toBe(false);
  });
});

describe('选中上限（第 7 只拦截）', () => {
  it('纯函数：第 7 只被拒且原集合不变', () => {
    const six = FIXTURE_CODES.slice(0, 6);
    const { ok, next } = tryToggleSelection(six, FIXTURE_CODES[6] as string);
    expect(ok).toBe(false);
    expect(next).toEqual(six);
  });

  it('toggleProduct 被拒时零请求、已选不变', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes(FIXTURE_CODES.slice(0, 6));
    const before = apiCalls.series;
    const result = await store.toggleProduct(FIXTURE_CODES[6] as string);
    expect(result.ok).toBe(false);
    expect(result.message).toContain('最多同屏 6 只');
    expect(store.selectedCount).toBe(6);
    expect(apiCalls.series).toBe(before);
    expect(seriesCallCount(FIXTURE_CODES[6] as string)).toBe(0);
  });

  it('setSelectedCodes 越界入参按上限截断', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes(FIXTURE_CODES.slice(0, 8));
    expect(store.selectedCount).toBe(6);
  });
});

describe('窗口：切片、不重置、索引', () => {
  it('预设区间为日历年月锚点且索引落轴内', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    store.applyPreset('from-2026');
    expect(store.windowFrom).toBe('2026-01-01');
    const n = store.axisDates.length;
    expect(store.windowStartIdx).toBeGreaterThanOrEqual(0);
    expect(store.windowEndIdx).toBe(n - 1);
    expect(store.windowStartIdx).toBeLessThan(n);
  });

  it('已自定义后增删产品不重置区间', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    store.applyPreset('from-2025');
    const from = store.windowFrom;
    const to = store.windowTo;
    expect(from).toBe('2025-01-01');
    await store.setSelectedCodes([FIXTURE_CODES[0] as string, FIXTURE_CODES[1] as string]);
    expect(store.windowFrom).toBe(from);
    expect(store.windowTo).toBe(to);
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    expect(store.windowFrom).toBe(from);
  });

  it('滑块百分比与索引互逆', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    store.setWindowPercent(0, 50);
    expect(store.windowRange).toEqual([0, 50]);
    expect(store.windowEndIdx).toBe(Math.round((store.axisDates.length - 1) * 0.5));
    store.setWindowPercent(100, 100);
    expect(store.windowStartIdx).toBe(store.axisDates.length - 1);
  });

  it('起>止 写入被拒（不污染窗口）', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    store.applyPreset('ytd');
    const before = { from: store.windowFrom, to: store.windowTo };
    expect(store.setWindowDates('2026-05-01', '2025-05-01')).toBe(false);
    expect(store.windowFrom).toBe(before.from);
    expect(store.windowTo).toBe(before.to);
  });
});

describe('归一与窗口指标（只切片/归一/取极值）', () => {
  it('cumReturnNormalized 基日 = 0，基日前为 null', () => {
    const bundle = makeBundle('X1');
    const series = cumReturnNormalized(bundle, 10);
    expect(series[9]).toBeNull();
    expect(series[10]).toBe(0);
    expect(series[11]).toBeCloseTo(0.01 / 1.1, 10);
  });

  it('基日落在缺口时向后取第一个有效点', () => {
    const cum: (number | null)[] = [1, 1.01, null, null, 1.05, 1.06];
    const bundle = { ...makeBundle('X2', { dates: weeklyDates(6), cumulativeNav: cum }), cumulative_nav: cum };
    const series = cumReturnNormalized(bundle, 2);
    expect(series[2]).toBeNull();
    expect(series[3]).toBeNull();
    expect(series[4]).toBe(0);
    expect(series[5]).toBeCloseTo(1.06 / 1.05 - 1, 10);
  });

  it('缺口不连线：null 原样透传（禁止补 0）', () => {
    const cum: (number | null)[] = [1, 1.02, null, 1.05];
    const bundle = { ...makeBundle('X3', { dates: weeklyDates(4), cumulativeNav: cum }), cumulative_nav: cum };
    const series = cumReturnNormalized(bundle, 0);
    expect(series).toHaveLength(4);
    expect(series[0]).toBe(0);
    expect(series[1]).toBeCloseTo(0.02, 12);
    expect(series[2]).toBeNull();
    expect(series[3]).toBeCloseTo(0.05, 12);
  });

  it('windowMetrics 的最大回撤 = drawdown 切片最小值（保留负号）', () => {
    const bundle = makeBundle('X4');
    const metrics = windowMetricsOf(bundle, 0, bundle.dates.length - 1, bundle.dates[0] as string, bundle.end as string);
    const slice = bundle.drawdown.slice(0, bundle.dates.length) as number[];
    expect(metrics.maxDrawdown).toBe(Math.min(...slice));
    expect(metrics.maxDrawdown).toBeLessThan(0);
    expect(metrics.currentDrawdown).toBe(slice[slice.length - 1]);
  });

  it('windowMetrics 的区间收益 = 归一序列末值', () => {
    const bundle = makeBundle('X5');
    const metrics = windowMetricsOf(bundle, 0, bundle.dates.length - 1, bundle.dates[0] as string, bundle.end as string);
    const last = bundle.cumulative_nav[bundle.cumulative_nav.length - 1] as number;
    expect(metrics.rangeReturn).toBeCloseTo(last / (bundle.cumulative_nav[0] as number) - 1, 10);
    expect(metrics.pointCount).toBe(bundle.dates.length);
    expect(metrics.nullCount).toBe(0);
  });

  it('store.windowMetrics 与产品窗口一致，契约未提供字段恒 null', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    store.applyPreset('from-2026');
    await store.loadProducts();
    const metrics = store.windowMetrics[FIXTURE_CODES[0] as string];
    expect(metrics).toBeDefined();
    expect(metrics?.volatility).toBeNull();
    expect(metrics?.sharpe).toBeNull();
    expect(metrics?.annualLinear).toBe(0.6712);
    expect(metrics?.productType).toBe('固定收益类');
    const axis = store.axisDates;
    const bounds = productWindowBounds(
      store.selectedBundles[0] as ReturnType<typeof makeBundle>,
      axis,
      store.windowStartIdx,
      store.windowEndIdx,
    );
    expect(metrics?.pointCount).toBe(bounds[1] - bounds[0] + 1);
  });

  it('轴序列与共享 dates 等长（多产品并集）', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string, FIXTURE_CODES[1] as string]);
    const series = store.axisSeries('return');
    expect(series).toHaveLength(2);
    for (const s of series) expect(s.data).toHaveLength(store.axisDates.length);
    expect(store.axisSeries('drawdown')[0]?.data).toHaveLength(store.axisDates.length);
  });

  it('并集轴在缺口处不连线（该产品无此日 → null）', async () => {
    const store = useSeriesStore();
    // P00 全轴 261 点；P01 只给前 10 个点 → 并集后 P01 在轴尾段恒 null。
    const partial = makeBundle(FIXTURE_CODES[1] as string, { dates: weeklyDates(10) });
    store.bundles.set(FIXTURE_CODES[0] as string, makeBundle(FIXTURE_CODES[0] as string));
    store.bundles.set(FIXTURE_CODES[1] as string, partial);
    store.selectedCodes = [FIXTURE_CODES[0] as string, FIXTURE_CODES[1] as string];
    const series = store.axisSeries('drawdown');
    const short = series.find((s) => s.code === FIXTURE_CODES[1] as string);
    expect(short?.data[0]).not.toBeNull();
    expect(short?.data[store.axisDates.length - 1]).toBeNull();
  });

  it('window write does not cascade into series rewrite', async () => {
    const store = useSeriesStore();
    await store.setSelectedCodes([FIXTURE_CODES[0] as string]);
    const full = store.axisSeries('return')[0]?.data.slice();
    store.setWindowPercent(0, 100);
    expect(store.axisSeries('return')[0]?.data).toEqual(full);
    store.setWindowPercent(30, 70);
    const zoomed = store.axisSeries('return')[0]?.data ?? [];
    expect(zoomed).toHaveLength(full?.length ?? 0);
    expect(store.windowRange).toEqual([30, 70]);
    expect(zoomed.filter((v) => v !== null).length).toBeLessThan(
      (full ?? []).filter((v) => v !== null).length,
    );
    expect(zoomed[zoomed.length - 1]).not.toBeNull();
  });
});
