/**
 * 数字与日期格式化（S2 冻结口径）。
 * 原则：只做展示层格式化，不做任何指标计算；null / undefined 一律渲染 DASH（'—'），禁止补 0。
 */

/** 空值占位符（契约「缺失值只能是 null」→ 前端必须显式显示为空，不能显示 0）。 */
export const DASH = '—';

/** 一年天数（年化「外推值」判定阈值，口径同契约 annual 描述：d = 实际收益天数）。 */
export const DAYS_PER_YEAR = 365;

/**
 * 带正负号的百分比：+1.23% / -4.56% / 0.00%；空值 → '—'。
 * 「正红负绿零灰且带正负号」由此保证：真零不带号；四舍五入到 0 的极小值仍带方向号
 * （-0.00% 与 pctColorClass 的负绿一致，不伪装成零）。
 */
export function fmtPctSigned(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  if (value === 0) return `${(0).toFixed(digits)}%`;
  const scaled = value * 100;
  const fixed = scaled.toFixed(digits);
  if (Number(fixed) === 0) return `${value > 0 ? '+' : '-'}${(0).toFixed(digits)}%`;
  return `${scaled > 0 ? '+' : ''}${fixed}%`;
}

/** 轴刻度用百分比（整数字，正数不带号）。 */
export function fmtPctAxis(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return DASH;
  return `${(value * 100).toFixed(digits)}%`;
}

/**
 * 轴刻度用带符号百分比（回撤轴专用）：负值必须带负号，0 不带号。
 * 定宽 digits 不足时小刻度会被四舍五入成 '0%'（实跑已复现），故回撤轴按 2 位传入。
 */
export function fmtPctAxisSigned(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return DASH;
  const pct = value * 100;
  if (Math.abs(pct) < 0.5 / 10 ** digits) return '0%';
  return `${pct > 0 ? '+' : ''}${pct.toFixed(digits)}%`;
}

/** 净值：4 位小数；空值 → '—'。 */
export function fmtNav(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return value.toFixed(digits);
}

/** 日期或空值。 */
export function fmtDate(value: string | null | undefined): string {
  return value === null || value === undefined || value === '' ? DASH : value;
}

/** 正红 / 负绿 / 零灰 / 空灰（Tailwind 类，A 股涨跌色习惯）。 */
export function pctColorClass(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return 'text-slate-400';
  const rounded = Math.round(value * 1e6) / 1e6;
  if (rounded > 0) return 'text-red-600';
  if (rounded < 0) return 'text-green-700';
  return 'text-slate-400';
}

/** 回撤单元格：恒 ≤0，保留负号，统一灰蓝（潜水图语义，不做涨跌色）。 */
export function drawdownColorClass(value: number | null | undefined): string {
  return value === null || value === undefined ? 'text-slate-400' : 'text-[#7A4E57]';
}

/** 区间天数（UTC 日差，用于「外推值」判定）。 */
export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((Date.parse(`${toIso}T00:00:00Z`) - Date.parse(`${fromIso}T00:00:00Z`)) / 86_400_000);
}

/** 是否需要标「外推值」：窗口实际跨度 < 365 天。 */
export function isExtrapolated(windowDays: number | null): boolean {
  return windowDays !== null && Number.isFinite(windowDays) && windowDays < DAYS_PER_YEAR;
}

/** 年化口径标签。 */
export function annualModeLabel(mode: 'linear' | 'compound'): string {
  return mode === 'linear' ? '线性' : '复合';
}
