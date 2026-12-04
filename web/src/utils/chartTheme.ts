/**
 * 图表主题与配色（规格书 §6：utils/chartTheme.ts 中统一常量 CHART_GROUP）。
 *
 * 口径来源：
 *   - 六色顺序与「白底令牌」为 S2 冻结口径（用户 2026-12-05 规则清单）；
 *   - 数据字段一律取自 F:\Code\DataHub\contracts\datahub-fund-v1.openapi.yaml（v3 契约，§8 读取契约），
 *     本文件只做视觉，不做任何指标计算。
 */

/** 规格书 §6：所有联动图共享同一个 ECharts group，connect 后 dataZoom/tooltip 原生广播。 */
export const CHART_GROUP = 'dashboard';

/** 六色顺序（冻结）。索引即色槽，槽位分配见 assignColors。 */
export const CHART_PALETTE: readonly string[] = [
  '#2F5D8A',
  '#4F7B72',
  '#8A6D3B',
  '#7A4E57',
  '#5B6673',
  '#6B5E85',
];

/** 色槽数 = 面板上限：最多 6 只产品同屏（增删只腾挪槽位，不改已选色）。 */
export const MAX_SELECTED_PRODUCTS = CHART_PALETTE.length;

/** 白底令牌：背景纯白、主文字深海军蓝、次要文字灰蓝、数字等宽。 */
export const CHART_THEME = {
  background: '#ffffff',
  /** 深海军蓝 —— 轴标题/主文字。 */
  textPrimary: '#12263F',
  /** 灰蓝 —— 次要文字/刻度。 */
  textSecondary: '#5B6673',
  axisLine: '#CBD5E1',
  splitLine: '#EEF2F7',
  /** 网格留白：低透明产品色面积填充。 */
  areaOpacity: 0.12,
  fontSize: 11,
  fontFamily: "system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif",
  /** 等宽数字族：canvas 侧只能靠字体族实现（zrender 无 font-variant 通道），DOM 侧用 .font-num。 */
  numericFontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  grid: { left: 56, right: 20, top: 30, bottom: 36 },
} as const;

/** 零线／基线（回撤轴 max:0、归一收益基日 0%）。 */
export const BASELINE_COLOR = CHART_THEME.axisLine;

/* ------------------------------------------------------------------ *
 * 颜色稳定分配：排序表 + 首次出现序
 * ------------------------------------------------------------------ *
 * 不用哈希取模（新增/删除会让已选产品换色）。规则：
 *   1) 入参先按 product_code 字典序排序（排序表）——同一批入参恒定得到同一处理顺序；
 *   2) 已在槽位里的 code 保持原槽（首次出现序锁定，增删不改色）；
 *   3) 新 code 取「最小空闲槽」；无空槽时取本次活动集合外的槽位（即只回收未选中者的槽）；
 *   4) history 记录首次出现序，仅供调试与稳定回退。
 * 槽位是会话级模块单例：刷新页面重新分配，同一会话内跨组件一致。
 */

const slots: (string | null)[] = CHART_PALETTE.map(() => null);

/** 首次出现序（审计用）。 */
const firstSeenOrder: string[] = [];

/** 当前槽位表快照（测试与调试）。 */
export function colorSlots(): readonly (string | null)[] {
  return slots.slice();
}

/** 首次出现序快照。 */
export function colorHistory(): readonly string[] {
  return firstSeenOrder.slice();
}

/** 会话内重置（测试用；生产代码不调）。 */
export function resetColorSlots(): void {
  for (let i = 0; i < slots.length; i += 1) slots[i] = null;
  firstSeenOrder.length = 0;
}

/**
 * 为活动产品集合分配颜色，返回 code → color 映射。
 * 保证：已在活动集合内的 code 再次调用不会换色（除非它被移出集合后槽位被别人取走）。
 */
export function assignColors(activeCodes: readonly string[]): Map<string, string> {
  const codes = [...new Set(activeCodes)].sort(compareCode);
  if (codes.length > slots.length) {
    // 超上限时截断到 6（UI 层已拦截第 7 只，这里只是兜底，不抛错打断渲染）。
    codes.length = slots.length;
  }
  const active = new Set(codes);

  // 1) 回收：不属于当前活动集合的旧占用者先让出槽位（保持已选者不动）。
  for (let i = 0; i < slots.length; i += 1) {
    const holder = slots[i];
    if (holder !== null && !active.has(holder)) slots[i] = null;
  }

  // 2) 新来者按字典序取最小空闲槽。
  for (const code of codes) {
    if (slots.includes(code)) continue;
    let free = slots.findIndex((s) => s === null);
    if (free < 0) {
      // 理论不可达（活动数 ≤ 槽数）；兜底按首次出现序取模，保证有颜色。
      free = Math.max(firstSeenOrder.indexOf(code), 0) % slots.length;
    }
    slots[free] = code;
    if (!firstSeenOrder.includes(code)) firstSeenOrder.push(code);
  }

  const map = new Map<string, string>();
  for (const code of codes) {
    const index = slots.indexOf(code);
    map.set(code, CHART_PALETTE[index === -1 ? 0 : index]);
  }
  return map;
}

/** 单只产品的颜色（等价于 assignColors([code, ...])[code]，供 tooltip/卡片取色）。 */
export function colorForProduct(code: string, activeCodes: readonly string[] = [code]): string {
  return assignColors(activeCodes).get(code) ?? CHART_PALETTE[0];
}

/** product_code 字典序（升序，稳定）。 */
export function compareCode(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

/** 十六进制色 → rgba 字符串（面积填充用低透明产品色，不引入额外依赖）。 */
export function withAlpha(hex: string, alpha: number): string {
  const value = hex.replace('#', '');
  const full = value.length === 3 ? value.split('').map((c) => c + c).join('') : value;
  const num = Number.parseInt(full, 16);
  const r = (num >> 16) & 255;
  const g = (num >> 8) & 255;
  const b = num & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

/* ------------------------------------------------------------------ *
 * 共享 option 片段（三条铁律的落地件）
 * ------------------------------------------------------------------ */

/** 铁律 2 配套：十字光标跨图同步（规格书 §6 option.axisPointer.link）。 */
export function axisPointerLinkOption(): Record<string, unknown> {
  return {
    link: [{ xAxisIndex: 'all' }],
    label: { backgroundColor: CHART_THEME.textPrimary, fontFamily: CHART_THEME.numericFontFamily },
  };
}

/** 铁律 1：所有图共享同一 category 轴（同一 dates 数组）。 */
export function categoryAxisOption(dates: readonly string[]): Record<string, unknown> {
  return {
    type: 'category',
    boundaryGap: false,
    data: dates.slice(),
    axisLine: { lineStyle: { color: CHART_THEME.axisLine } },
    axisTick: { show: false },
    axisLabel: {
      color: CHART_THEME.textSecondary,
      fontSize: CHART_THEME.fontSize,
      fontFamily: CHART_THEME.numericFontFamily,
      hideOverlap: true,
    },
  };
}

export function valueAxisOption(extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    type: 'value',
    axisLabel: {
      color: CHART_THEME.textSecondary,
      fontSize: CHART_THEME.fontSize,
      fontFamily: CHART_THEME.numericFontFamily,
      formatter: (v: number) => `${(v * 100).toFixed(0)}%`,
    },
    axisLine: { show: false },
    splitLine: { lineStyle: { color: CHART_THEME.splitLine } },
    ...extra,
  };
}

/**
 * dataZoom 配置（铁律：页面只有一个可见 slider）。
 * sliderAxisIndex 为 null 时该实例只挂 inside（滚轮/触控），滑块由另一实例承担。
 *
 * window 传入 = 把 store 窗口写进 option（承担同步的实例必须这样做，
 * 否则 setOption 会把滑块弹回 0–100 并回灌 store，形成递归更新）；
 * 不传 = 沿用实例当前缩放（connect 广播的跟随实例用，避免跟随者把别人的缩放覆盖掉）。
 */
export function dataZoomOption(slider: boolean, window?: [number, number]): Record<string, unknown>[] {
  const at = window === undefined ? {} : { start: window[0], end: window[1] };
  const inside = {
    type: 'inside',
    xAxisIndex: 0,
    zoomOnMouseWheel: true,
    moveOnMouseMove: true,
    ...at,
  };
  if (!slider) return [inside];
  const sliderBar = {
    type: 'slider',
    xAxisIndex: 0,
    height: 20,
    bottom: 8,
    borderColor: CHART_THEME.axisLine,
    fillerColor: withAlpha(CHART_PALETTE[0], 0.08),
    handleStyle: { color: '#ffffff', borderColor: CHART_THEME.textSecondary },
    textStyle: { color: CHART_THEME.textSecondary, fontSize: CHART_THEME.fontSize },
    dataBackground: {
      lineStyle: { color: CHART_THEME.axisLine },
      areaStyle: { color: CHART_THEME.splitLine },
    },
    ...at,
  };
  return [inside, sliderBar];
}

/** 基础 option 骨架：白底 + 联动光标 + 提示框。 */
export function baseOption(withSlider: boolean, window?: [number, number]): Record<string, unknown> {
  return {
    backgroundColor: CHART_THEME.background,
    animation: false,
    axisPointer: axisPointerLinkOption(),
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: CHART_THEME.textSecondary } },
      backgroundColor: CHART_THEME.background,
      borderColor: CHART_THEME.axisLine,
      textStyle: { color: CHART_THEME.textPrimary, fontSize: CHART_THEME.fontSize },
      confine: true,
    },
    dataZoom: dataZoomOption(withSlider, window),
  };
}
