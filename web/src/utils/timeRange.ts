/**
 * 时间区间预设（S2 冻结口径：自定义/YTD/2024 起/2025 起/2026 起/近三年/近一年/近六个月）。
 *
 * 两条硬要求：
 *   1. 全部按「日历年月」推算，禁止 365×n 天近似（近三年 = 同月同日回退 3 个日历年）；
 *   2. 预设只做前端切片，不改 API range（数据恒 5y 全量包）→ 切换区间零请求。
 */

export const CUSTOM_PRESET = 'custom';
export const YTD_PRESET = 'ytd';
export const LAST_3Y_PRESET = 'last-3y';
export const LAST_1Y_PRESET = 'last-1y';
export const LAST_6M_PRESET = 'last-6m';

/** 静态预设 + 「from-YYYY」系列（年份由数据截至日推出，不写死 2024/2025/2026）。 */
export type TimePresetKey =
  | typeof CUSTOM_PRESET
  | typeof YTD_PRESET
  | typeof LAST_3Y_PRESET
  | typeof LAST_1Y_PRESET
  | typeof LAST_6M_PRESET
  | `from-${number}`;

export interface DateWindow {
  from: string;
  to: string;
}

export interface TimePreset {
  key: TimePresetKey;
  label: string;
  /** null = 自定义（无固定推算式）。 */
  resolve: ((anchor: string) => DateWindow) | null;
}

const DAY_MS = 86_400_000;

/** 'YYYY-MM-DD' → UTC 日序号（不用本地时区，避免宿主时区改变结果）。 */
function dayNumber(iso: string): number {
  return Math.floor(Date.parse(`${iso.slice(0, 10)}T00:00:00Z`) / DAY_MS);
}

/** 某年某月天数（UTC）。 */
export function daysInMonth(year: number, monthOneBased: number): number {
  return new Date(Date.UTC(year, monthOneBased, 0)).getUTCDate();
}

/**
 * 日历年月平移：月内日期同号优先，月末溢出截到该月最后一天（1 年 2 月 29 日回退 1 年 → 2 月 28 日）。
 */
export function shiftCalendar(iso: string, years: number, months = 0): string {
  const y = Number(iso.slice(0, 4));
  const m = Number(iso.slice(5, 7));
  const d = Number(iso.slice(8, 10));
  const total = y * 12 + (m - 1) + years * 12 + months;
  const targetYear = Math.floor(total / 12);
  const targetMonth = (total % 12 + 12) % 12; // 0 基
  const day = Math.min(d, daysInMonth(targetYear, targetMonth + 1));
  const pad = (n: number): string => String(n).padStart(2, '0');
  return `${String(targetYear).padStart(4, '0')}-${pad(targetMonth + 1)}-${pad(day)}`;
}

/** 年初（1 月 1 日）。 */
export function startOfYear(iso: string, yearOffset = 0): string {
  return `${Number(iso.slice(0, 4)) + yearOffset}-01-01`;
}

/** ISO 日期大小比较（字典序等价于时间序，YYYY-MM-DD 前提成立）。 */
export function compareDate(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * 预设表：以数据截至日为锚点。
 * 「Y 起」三档 = 锚点年、锚点年-1、锚点年-2（现网锚点 2026-12-03 → 2024 起/2025 起/2026 起）。
 */
export function buildPresets(anchor: string): TimePreset[] {
  const endYear = Number(anchor.slice(0, 4));
  const fromPresets: TimePreset[] = [endYear - 2, endYear - 1, endYear].map((year) => ({
    key: `from-${year}` as TimePresetKey,
    label: `${year}起`,
    resolve: (): DateWindow => ({ from: `${year}-01-01`, to: anchor }),
  }));

  return [
    { key: CUSTOM_PRESET, label: '自定义', resolve: null },
    {
      key: YTD_PRESET,
      label: 'YTD',
      resolve: (a): DateWindow => ({ from: startOfYear(a), to: a }),
    },
    ...fromPresets,
    {
      key: LAST_3Y_PRESET,
      label: '近三年',
      resolve: (a): DateWindow => ({ from: shiftCalendar(a, -3), to: a }),
    },
    {
      key: LAST_1Y_PRESET,
      label: '近一年',
      resolve: (a): DateWindow => ({ from: shiftCalendar(a, -1), to: a }),
    },
    {
      key: LAST_6M_PRESET,
      label: '近六个月',
      resolve: (a): DateWindow => ({ from: shiftCalendar(a, 0, -6), to: a }),
    },
  ];
}

/** 预设 → 窗口；自定义或未识别 key 返回 null（不改动现有窗口）。 */
export function resolvePreset(key: TimePresetKey, anchor: string): DateWindow | null {
  const preset = buildPresets(anchor).find((p) => p.key === key);
  if (!preset || preset.resolve === null) return null;
  return preset.resolve(anchor);
}

/**
 * 就地校验：起 > 止 → 返回错误文案（组件显示红字，且不写 store、不发请求）。
 * 空值与非 YYYY-MM-DD 也在此拦住。
 */
export function validateWindow(window: Partial<DateWindow>): string | null {
  const { from, to } = window;
  if (!from || !to) return '起止日期不能为空';
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to)) return '日期格式需为 YYYY-MM-DD';
  if (dayNumber(from) > dayNumber(to)) return '起始日期晚于结束日期';
  return null;
}

/** 窗口天数（含首末，UTC 日差 + 1）；供「外推值」判定与页脚展示。 */
export function windowDays(window: DateWindow): number {
  return dayNumber(window.to) - dayNumber(window.from) + 1;
}
