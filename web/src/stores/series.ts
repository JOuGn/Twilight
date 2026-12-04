import { defineStore } from 'pinia';
import { getHealth, getProducts, getSeriesBundle } from '../api/series';
import {
  alignToAxis,
  firstIndexAtOrAfter,
  indicesToPercent,
  lastIndexAtOrBefore,
  percentToIndices,
  unionDates,
  windowIndices,
} from '../utils/axis';
import { MAX_SELECTED_PRODUCTS, assignColors, compareCode } from '../utils/chartTheme';
import { isExtrapolated } from '../utils/format';
import { resolvePreset, type TimePresetKey } from '../utils/timeRange';
import type { BundleStatus, Health, ProductsResponse, RangeKey, SeriesBundle } from '../types/series';

/**
 * 规格书 §5：store 是唯一数据源，图表组件禁止自行发请求。
 *
 * S2 落地要点：
 *   1. 缓存 Map<code, SeriesBundle>，LRU 上限 CACHE_LIMIT=20（命中重插刷新序，淘汰优先非选中者）；
 *   2. 数据恒按 range='5y' 全量拉取（契约「单产品一次拉全 5 年包」），时间条/预设/滑块只在前端切片，
 *      故「切换已缓存产品 / 切换区间 / 切换年化」= 零请求；
 *   3. 视窗唯一真相 = windowFrom/windowTo（日期），windowRange（dataZoom 百分比）由它派生；
 *      增删产品时日期不变 → 区间不重置；
 *   4. 指标只做「切片 / 归一 / 取极值」：cumReturnNormalized（起点重定基 0%）与 windowMetrics
 *      （区间收益、最大回撤、当前回撤均从 bundle.ret / bundle.drawdown / bundle.cumulative_nav 取），
 *      禁止前端 pct_change / cummax 类再计算。
 */
export const CACHE_LIMIT = 20;

/** 数据拉取 range：固定全量包，时间窗只在前端切。 */
export const LOAD_RANGE: RangeKey = '5y';

export type AnnualMode = 'linear' | 'compound';

/** 联动图用的序列描述（组件只渲染，不碰 api）。 */
export interface ChartSeries {
  code: string;
  name: string;
  color: string;
  /** 与共享轴等长；缺失或窗外 = null（category 轴上不连线）。 */
  data: (number | null)[];
}

/** 窗口指标：逐字段标明取数口径，全部来自 bundle（契约未提供的字段恒 null）。 */
export interface WindowMetrics {
  code: string;
  name: string;
  /** 产品类型取自 products 目录（SeriesBundle 无该字段）。 */
  productType: string | null;
  status: BundleStatus;
  /** 窗口内该产品的实际有效区间（首末有效点）。 */
  actualFrom: string | null;
  actualTo: string | null;
  /** 窗口内有效点数 / null 缺口数。 */
  pointCount: number;
  nullCount: number;
  /** 区间收益 = 归一序列末值。 */
  rangeReturn: number | null;
  /** 最大回撤 = drawdown 切片最小值（保留负号）。 */
  maxDrawdown: number | null;
  /** 当前回撤 = drawdown 切片最后一个有效值。 */
  currentDrawdown: number | null;
  /** 双年化直取 bundle.annual，不重算。 */
  annualLinear: number | null;
  annualCompound: number | null;
  /** 契约 v3 未提供波动率/夏普（SeriesBundle 无该字段）→ 恒 null，UI 显示 '—'。 */
  volatility: null;
  sharpe: null;
  /** 窗口天数（日历年月口径）。 */
  windowDays: number | null;
  /** 窗口 <365 天 → 年化旁标「外推值」。 */
  extrapolated: boolean;
}

interface SeriesState {
  bundles: Map<string, SeriesBundle>;
  products: ProductsResponse | null;
  health: Health | null;
  /** 选中产品码（点选序；渲染与配色前一律按 product_code 升序）。 */
  selectedCodes: string[];
  range: RangeKey;
  presetKey: TimePresetKey | '';
  windowFrom: string | null;
  windowTo: string | null;
  /** dataZoom 百分比（派生自 windowFrom/To）。 */
  windowRange: [number, number];
  annualMode: AnnualMode;
  loading: boolean;
  error: string | null;
}

/** 选中上限拦截（纯函数，组件与测试共用同一判定）。 */
export function tryToggleSelection(
  codes: readonly string[],
  code: string,
  limit = MAX_SELECTED_PRODUCTS,
): { ok: boolean; next: string[] } {
  if (codes.includes(code)) return { ok: true, next: codes.filter((c) => c !== code) };
  if (codes.length >= limit) return { ok: false, next: codes.slice() };
  return { ok: true, next: [...codes, code] };
}

/** product_code 升序去重。 */
function sortCodes(codes: readonly string[]): string[] {
  return [...new Set(codes)].sort(compareCode);
}

/** 选中且已缓存的 bundle（code 升序）。 */
function bundlesOf(state: SeriesState): SeriesBundle[] {
  return sortCodes(state.selectedCodes)
    .map((code) => state.bundles.get(code))
    .filter((b): b is SeriesBundle => b !== undefined);
}

/** 共享轴窗口 → 产品自身序列下标区间（闭区间；无重叠时 start > end）。 */
export function productWindowBounds(
  bundle: SeriesBundle,
  axis: readonly string[],
  start: number,
  end: number,
): [number, number] {
  const n = bundle.dates.length;
  if (n === 0) return [0, -1];
  const from = axis[start];
  const to = axis[end];
  const s = from === undefined ? 0 : Math.max(0, firstIndexAtOrAfter(bundle.dates, from));
  const e = to === undefined ? n - 1 : lastIndexAtOrBefore(bundle.dates, to);
  return [s, e];
}

/**
 * 重定基基日下标：fromIdx 起（含）第一个有效累计净值点；无有效点返回 -1。
 * cumReturnNormalized 与轴序列共用，保证「基日 = 0%」与「基日前不画」两处口径一致。
 */
export function rebaseIndex(bundle: SeriesBundle, fromIdx: number): number {
  const n = bundle.dates.length;
  if (n === 0) return -1;
  let base = Math.min(Math.max(fromIdx, 0), n - 1);
  while (base < n) {
    const v = bundle.cumulative_nav[base];
    if (v !== null && v !== 0) break;
    base += 1;
  }
  return base < n ? base : -1;
}

/**
 * 累计收益重定基：以 fromIdx 为基日 → 0%，其后每点 = cumulative_nav[i] / cumulative_nav[base] - 1。
 *
 * 两处刻意为之：
 *   - 用累计净值比值而非 Π(1+ret)：ret 是期间收益，估值缺口那期的收益不进 ret（契约缺口只留 null），
 *     连乘会漏掉断供区间；比值是纯归一，不做 pct_change 展开。
 *   - base 点自身无效时向后取第一个有效点作基日（基日恒 0%）；全窗无有效点 → 全 null。
 */
export function cumReturnNormalized(bundle: SeriesBundle, fromIdx: number): (number | null)[] {
  const n = bundle.dates.length;
  const out: (number | null)[] = new Array<(number | null)>(n).fill(null);
  const base = rebaseIndex(bundle, fromIdx);
  if (base < 0) return out;
  const baseNav = bundle.cumulative_nav[base] as number;
  out[base] = 0;
  for (let i = base + 1; i < n; i += 1) {
    const v = bundle.cumulative_nav[i];
    out[i] = v === null ? null : v / baseNav - 1;
  }
  return out;
}

/** 产品序列在自身下标 [start, end] 上的窗口指标：只切片与取极值。 */
export function windowMetricsOf(
  bundle: SeriesBundle,
  start: number,
  end: number,
  from: string | null,
  to: string | null,
): WindowMetrics {
  const n = bundle.dates.length;
  const lo = Math.min(Math.max(start, 0), Math.max(n - 1, 0));
  const hi = Math.min(Math.max(end, -1), n - 1);
  let pointCount = 0;
  let nullCount = 0;
  let firstValidIdx = -1;
  let lastValidIdx = -1;
  let maxDrawdown: number | null = null;
  let currentDrawdown: number | null = null;
  for (let i = lo; i <= hi; i += 1) {
    const nav = bundle.cumulative_nav[i] ?? null;
    if (nav === null) {
      nullCount += 1;
    } else {
      pointCount += 1;
      if (firstValidIdx < 0) firstValidIdx = i;
      lastValidIdx = i;
    }
    const dd = bundle.drawdown[i] ?? null;
    if (dd === null) continue;
    if (maxDrawdown === null || dd < maxDrawdown) maxDrawdown = dd;
    currentDrawdown = dd;
  }
  const normalized = cumReturnNormalized(bundle, lo);
  const days = from !== null && to !== null ? dayDiff(from, to) + 1 : null;
  return {
    code: bundle.code,
    name: bundle.name,
    productType: null,
    status: bundle.status,
    actualFrom: firstValidIdx >= 0 ? bundle.dates[firstValidIdx] : null,
    actualTo: lastValidIdx >= 0 ? bundle.dates[lastValidIdx] : null,
    pointCount,
    nullCount,
    rangeReturn: lastValidIdx >= 0 ? normalized[lastValidIdx] : null,
    maxDrawdown,
    currentDrawdown,
    annualLinear: bundle.annual.linear,
    annualCompound: bundle.annual.compound,
    volatility: null,
    sharpe: null,
    windowDays: days,
    extrapolated: isExtrapolated(days),
  };
}

function dayDiff(fromIso: string, toIso: string): number {
  return Math.round((Date.parse(`${toIso.slice(0, 10)}T00:00:00Z`) - Date.parse(`${fromIso.slice(0, 10)}T00:00:00Z`)) / 86_400_000);
}

export const useSeriesStore = defineStore('series', {
  state: (): SeriesState => ({
    bundles: new Map<string, SeriesBundle>(),
    products: null,
    health: null,
    selectedCodes: [],
    range: LOAD_RANGE,
    presetKey: '',
    windowFrom: null,
    windowTo: null,
    windowRange: [0, 100],
    annualMode: 'linear',
    loading: false,
    error: null,
  }),

  getters: {
    /** 已缓存产品码（LRU 序，最旧在前）。 */
    cachedCodes(state): string[] {
      return [...state.bundles.keys()];
    },
    cacheSize(state): number {
      return state.bundles.size;
    },
    has: (state) => (code: string): boolean => state.bundles.has(code),
    /** 选中 bundle（code 升序，配色/图例的稳定基准）。 */
    selectedBundles(state): SeriesBundle[] {
      return bundlesOf(state);
    },
    selectedCount(state): number {
      return state.selectedCodes.length;
    },
    /** 共享 x 轴：多产品日期并集（§6 铁律 1）。 */
    axisDates(state): string[] {
      return unionDates(bundlesOf(state));
    },
    /** 轴末日 = 预设锚点（数据实际截至日）。 */
    axisEnd(state): string | null {
      const dates = unionDates(bundlesOf(state));
      return dates.length > 0 ? (dates[dates.length - 1] as string) : (state.products?.data_as_of ?? null);
    },
    /** 当前视窗在共享轴上的起止索引。 */
    windowStartIdx(state): number {
      const dates = unionDates(bundlesOf(state));
      if (dates.length === 0) return 0;
      const idx = windowIndices(dates, state.windowFrom, state.windowTo);
      return idx === null ? 0 : idx[0];
    },
    windowEndIdx(state): number {
      const dates = unionDates(bundlesOf(state));
      if (dates.length === 0) return -1;
      const idx = windowIndices(dates, state.windowFrom, state.windowTo);
      return idx === null ? dates.length - 1 : idx[1];
    },
    /** 视窗首末日期（轴上的实际刻度）。 */
    windowDateBounds(state): [string, string] | null {
      const dates = unionDates(bundlesOf(state));
      const idx = windowIndices(dates, state.windowFrom, state.windowTo);
      if (idx === null) return null;
      const from = dates[idx[0]];
      const to = dates[idx[1]];
      return from === undefined || to === undefined ? null : [from, to];
    },
    /** code → 颜色（增删不改已选色）。 */
    colorMap(state): Map<string, string> {
      return assignColors(sortCodes(state.selectedCodes));
    },
    /** 逐产品窗口指标。 */
    windowMetrics(state): Record<string, WindowMetrics> {
      const bundles = bundlesOf(state);
      const axis = unionDates(bundles);
      const win = windowIndices(axis, state.windowFrom, state.windowTo) ?? [0, Math.max(axis.length - 1, 0)];
      const typeByCode = new Map<string, string | null>();
      for (const item of state.products?.items ?? []) typeByCode.set(item.product_code, item.product_type);
      const out: Record<string, WindowMetrics> = {};
      for (const bundle of bundles) {
        const [s, e] = productWindowBounds(bundle, axis, win[0], win[1]);
        const metrics = windowMetricsOf(bundle, s, e, state.windowFrom, state.windowTo);
        out[bundle.code] = { ...metrics, productType: typeByCode.get(bundle.code) ?? null };
      }
      return out;
    },
    /** 年化展示值（只切 annual.linear/compound 字段，不重算）。 */
    annualValue: (state) => (bundle: SeriesBundle | null | undefined): number | null => {
      if (!bundle) return null;
      return state.annualMode === 'linear' ? bundle.annual.linear : bundle.annual.compound;
    },
    /** 轴对齐序列：kind='return' 归一累计收益，'drawdown' 回撤。图表唯一取数口。
     *
     * 与窗口的耦合刻意保持最小：收益序列只把「基日之前」置 null（基日 = 窗口起点后首个有效点），
     * 窗外右侧不再手工抹掉——dataZoom 已经裁剪。这样「图件事件 → 写窗口 → 序列变化」不会二次回灌，
     * 避免 LinkedChart 递归更新（实跑已复现并修复）。
     */
    axisSeries:
      (state) =>
      (kind: 'return' | 'drawdown'): ChartSeries[] => {
        const bundles = bundlesOf(state);
        const axis = unionDates(bundles);
        const win = windowIndices(axis, state.windowFrom, state.windowTo) ?? [0, Math.max(axis.length - 1, 0)];
        const axisIndexOf = new Map<string, number>();
        axis.forEach((d, i) => axisIndexOf.set(d, i));
        const colors = assignColors(sortCodes(state.selectedCodes));
        const out: ChartSeries[] = [];
        for (const bundle of bundles) {
          const [s] = productWindowBounds(bundle, axis, win[0], win[1]);
          const base = kind === 'return' ? rebaseIndex(bundle, s) : -1;
          const values: (number | null)[] = kind === 'return' ? cumReturnNormalized(bundle, s) : bundle.drawdown;
          const aligned = alignToAxis(bundle.dates, axis, values);
          const baseAxisIdx = base >= 0 ? (axisIndexOf.get(bundle.dates[base] as string) ?? -1) : -1;
          const data = baseAxisIdx >= 0 ? aligned.map((v, i) => (i < baseAxisIdx ? null : v)) : aligned;
          out.push({
            code: bundle.code,
            name: bundle.name,
            color: colors.get(bundle.code) ?? '#5B6673',
            data,
          });
        }
        return out;
      },
  },

  actions: {
    /** 产品目录（一次；下拉搜索走本地过滤，零请求）。 */
    async loadProducts(q?: string): Promise<void> {
      this.loading = true;
      this.error = null;
      try {
        this.products = await getProducts(q);
      } catch (e) {
        this.error = errorMessage(e);
      } finally {
        this.loading = false;
      }
    },

    /** 页脚健康信息（data_as_of / engine / source）。 */
    async loadHealth(): Promise<void> {
      try {
        this.health = await getHealth();
      } catch (e) {
        this.error = errorMessage(e);
      }
    },

    /** 单只产品的全量包（命中缓存零请求）。 */
    async loadBundle(code: string): Promise<void> {
      const hit = this.bundles.get(code);
      if (hit) {
        // LRU 刷新：Map 迭代序 = 插入序，命中需重插。
        this.bundles.delete(code);
        this.bundles.set(code, hit);
        return;
      }
      this.loading = true;
      this.error = null;
      try {
        const bundle = await getSeriesBundle(code, this.range);
        this.bundles.set(code, bundle);
        this.pruneCache();
      } catch (e) {
        this.error = errorMessage(e);
      } finally {
        this.loading = false;
      }
    },

    /**
     * 设定选中集合：只为「新增且未缓存」的产品发请求；
     * 窗口按日期保留 → 增删产品不重置区间。
     */
    async setSelectedCodes(codes: readonly string[]): Promise<void> {
      const next = sortCodes(codes).slice(0, MAX_SELECTED_PRODUCTS);
      const added = next.filter((c) => !this.bundles.has(c));
      this.selectedCodes = next;
      this.refreshWindow();
      if (added.length === 0) return; // 纯删除或全命中 → 零请求
      await Promise.all(added.map((code) => this.loadBundle(code)));
      this.pruneCache();
    },

    /** 点选/取消一只产品；第 7 只被拒（已选不变、零请求）。 */
    async toggleProduct(code: string): Promise<{ ok: boolean; message: string }> {
      const { ok, next } = tryToggleSelection(this.selectedCodes, code);
      if (!ok) {
        return {
          ok: false,
          message: `最多同屏 ${MAX_SELECTED_PRODUCTS} 只产品，请先取消一只再添加`,
        };
      }
      await this.setSelectedCodes(next);
      return { ok: true, message: '' };
    },

    /** 预设区间（零请求）。 */
    applyPreset(key: TimePresetKey): void {
      this.presetKey = key;
      const anchor = this.axisEnd;
      if (anchor === null) return;
      const resolved = resolvePreset(key, anchor);
      if (resolved === null) return; // 自定义：保留现有窗口，等日期输入
      this.windowFrom = resolved.from;
      this.windowTo = resolved.to;
      this.refreshWindow();
    },

    /** 自定义区间写入；非法区间由组件先拦住，这里再兜一层（不写 = 不发请求）。 */
    setWindowDates(from: string, to: string): boolean {
      if (from > to) return false;
      this.presetKey = 'custom';
      this.windowFrom = from;
      this.windowTo = to;
      this.refreshWindow();
      return true;
    },

    /** 滑块/滚轮缩放回写（图表事件唯一入口）。 */
    setWindowPercent(start: number, end: number): void {
      const dates = this.axisDates;
      const [s, e] = percentToIndices(dates.length, start, end);
      this.windowRange = [start, end];
      this.windowFrom = dates[s] ?? null;
      this.windowTo = dates[e] ?? null;
      this.presetKey = 'custom';
    },

    /** 年化口径切换（只切 annual 字段展示）。 */
    setAnnualMode(mode: AnnualMode): void {
      this.annualMode = mode;
    },

    /** 由日期窗口重导 windowRange 百分比（轴变化后必须调用，保持区间不变）。 */
    refreshWindow(): void {
      const dates = this.axisDates;
      if (dates.length === 0) {
        this.windowRange = [0, 100];
        return;
      }
      const idx = windowIndices(dates, this.windowFrom, this.windowTo);
      this.windowRange = idx === null ? [0, 100] : indicesToPercent(dates.length, idx[0], idx[1]);
    },

    /** LRU 淘汰：优先剔除未选中产品，避免同屏图被抽掉数据。 */
    pruneCache(): void {
      if (this.bundles.size <= CACHE_LIMIT) return;
      for (const code of [...this.bundles.keys()]) {
        if (this.bundles.size <= CACHE_LIMIT) break;
        if (!this.selectedCodes.includes(code)) this.bundles.delete(code);
      }
      while (this.bundles.size > CACHE_LIMIT) {
        const oldest = this.bundles.keys().next().value as string | undefined;
        if (oldest === undefined) break;
        this.bundles.delete(oldest);
      }
    },

    clearCache(): void {
      this.bundles.clear();
    },
  },
});

function errorMessage(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}
