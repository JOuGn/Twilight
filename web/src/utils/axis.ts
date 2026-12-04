/**
 * 共享时间轴工具（规格书 §6 铁律 1：所有图共享同一 dates 数组，type: 'category'）。
 * 本文件只做「切片 / 索引 / 百分比换算」，不做任何指标计算。
 */

import type { SeriesBundle } from '../types/series';

/** 多产品日期并集（升序、去重）；单产品即其自身 dates。 */
export function unionDates(bundles: readonly SeriesBundle[]): string[] {
  const set = new Set<string>();
  for (const b of bundles) {
    if (b.status !== 'ok') continue;
    for (const d of b.dates) set.add(d);
  }
  return [...set].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
}

/** 升序数组中第一个 >= iso 的下标；不存在返回 -1。 */
export function firstIndexAtOrAfter(dates: readonly string[], iso: string | null): number {
  if (!iso) return 0;
  let lo = 0;
  let hi = dates.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (dates[mid] >= iso) {
      ans = mid;
      hi = mid - 1;
    } else {
      lo = mid + 1;
    }
  }
  return ans;
}

/** 升序数组中最后一个 <= iso 的下标；不存在返回 -1。 */
export function lastIndexAtOrBefore(dates: readonly string[], iso: string | null): number {
  if (!iso) return dates.length - 1;
  let lo = 0;
  let hi = dates.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (dates[mid] <= iso) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return ans;
}

/**
 * 日期窗口 → 共享轴下标区间（闭区间）。
 * 窗口完全落在轴外时返回 null（组件显示空态，不发请求）。
 */
export function windowIndices(
  dates: readonly string[],
  from: string | null,
  to: string | null,
): [number, number] | null {
  if (dates.length === 0) return null;
  const start = Math.max(0, firstIndexAtOrAfter(dates, from));
  const end = Math.min(dates.length - 1, lastIndexAtOrBefore(dates, to));
  if (end < start) return null;
  return [start, end];
}

/**
 * 下标区间 → dataZoom 百分比（category 轴：位置 = index / (n-1)）。
 * n<=1 时退化为全窗 [0, 100]。
 */
export function indicesToPercent(count: number, start: number, end: number): [number, number] {
  if (count <= 1) return [0, 100];
  const span = count - 1;
  const clamp = (i: number): number => Math.min(1, Math.max(0, i / span));
  return [round2(clamp(start) * 100), round2(clamp(end) * 100)];
}

/** dataZoom 百分比 → 下标区间（与 indicesToPercent 互逆，误差 ≤1 个刻度）。 */
export function percentToIndices(count: number, start: number, end: number): [number, number] {
  if (count === 0) return [0, -1];
  if (count === 1) return [0, 0];
  const span = count - 1;
  const toIdx = (pct: number): number => Math.round((Math.min(100, Math.max(0, pct)) / 100) * span);
  const s = Math.min(toIdx(start), count - 1);
  const e = Math.max(toIdx(end), s);
  return [s, Math.min(e, count - 1)];
}

/**
 * 把产品自身序列对齐到共享轴：轴上有、产品无（或该产品该日缺失）→ null（图上不连线）。
 * 两指针线性扫，dates 与 bundle.dates 均升序。
 */
export function alignToAxis(
  bundleDates: readonly string[],
  axisDates: readonly string[],
  values: readonly (number | null)[],
): (number | null)[] {
  const out: (number | null)[] = axisDates.map(() => null);
  let i = 0;
  for (let j = 0; j < axisDates.length; j += 1) {
    while (i < bundleDates.length && bundleDates[i] < axisDates[j]) i += 1;
    if (i < bundleDates.length && bundleDates[i] === axisDates[j]) {
      out[j] = values[i] ?? null;
      i += 1;
    }
  }
  return out;
}

/** 共享轴下标 → 产品自身序列下标（找不到返回 -1）。 */
export function axisIndexToBundleIndex(
  bundleDates: readonly string[],
  axisDates: readonly string[],
  axisIndex: number,
): number {
  const target = axisDates[axisIndex];
  if (target === undefined) return -1;
  return bundleDates.findIndex((d) => d === target);
}

/** 窗口在共享轴上的起止日期（轴空则 null）。 */
export function windowDates(dates: readonly string[], start: number, end: number): [string, string] | null {
  const from = dates[start];
  const to = dates[end];
  if (from === undefined || to === undefined) return null;
  return [from, to];
}

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}
