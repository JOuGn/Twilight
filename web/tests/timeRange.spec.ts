import { describe, expect, it } from 'vitest';
import {
  CUSTOM_PRESET,
  LAST_1Y_PRESET,
  LAST_3Y_PRESET,
  LAST_6M_PRESET,
  YTD_PRESET,
  buildPresets,
  resolvePreset,
  shiftCalendar,
  validateWindow,
  windowDays,
} from '../src/utils/timeRange';

const ANCHOR = '2026-11-27';

function dayDiff(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000);
}

describe('时间预设（日历年月，非 365×n）', () => {
  it('预设集合齐备：自定义 + YTD + 三个「Y 起」+ 近三年/近一年/近六个月', () => {
    const keys = buildPresets(ANCHOR).map((p) => p.key);
    expect(keys).toEqual([
      CUSTOM_PRESET,
      YTD_PRESET,
      'from-2024',
      'from-2025',
      'from-2026',
      LAST_3Y_PRESET,
      LAST_1Y_PRESET,
      LAST_6M_PRESET,
    ]);
  });

  it('「Y 起」三档随锚点年份滚动', () => {
    const keys = buildPresets('2025-03-10').map((p) => p.key);
    expect(keys).toContain('from-2023');
    expect(keys).toContain('from-2025');
    expect(keys).not.toContain('from-2026');
  });

  it('YTD 与各「Y 起」起点恒为 1 月 1 日', () => {
    expect(resolvePreset(YTD_PRESET, ANCHOR)?.from).toBe('2026-01-01');
    expect(resolvePreset('from-2024', ANCHOR)).toEqual({ from: '2024-01-01', to: ANCHOR });
  });

  it('近三年 = 同月同日回退 3 个日历年，天数 ≠ 365×3', () => {
    const win = resolvePreset(LAST_3Y_PRESET, ANCHOR);
    expect(win).toEqual({ from: '2023-11-27', to: ANCHOR });
    if (!win) return;
    const days = dayDiff(win.from, win.to);
    expect(days).toBe(1096); // 含 2024 闰年
    expect(days).not.toBe(365 * 3);
    expect(windowDays(win)).toBe(1097); // 首末含端点
  });

  it('近六个月 = 月对齐（非 182 天近似）', () => {
    const win = resolvePreset(LAST_6M_PRESET, ANCHOR);
    expect(win).toEqual({ from: '2026-05-27', to: ANCHOR });
  });

  it('近一年 = 同月同日回退 1 年', () => {
    expect(resolvePreset(LAST_1Y_PRESET, ANCHOR)).toEqual({ from: '2025-11-27', to: ANCHOR });
  });

  it('月末溢出截到该月末', () => {
    expect(shiftCalendar('2026-01-31', 0, -6)).toBe('2025-07-31');
    expect(shiftCalendar('2026-03-31', 0, -1)).toBe('2026-02-28');
  });

  it('2 月 29 日按闰年回退', () => {
    expect(shiftCalendar('2024-02-29', -1)).toBe('2023-02-28');
    expect(shiftCalendar('2024-02-29', -4)).toBe('2020-02-29');
  });

  it('自定义预设不改动现有窗口（resolve 返回 null）', () => {
    expect(resolvePreset(CUSTOM_PRESET, ANCHOR)).toBeNull();
  });
});

describe('就地校验（起>止 不发请求的前置门）', () => {
  it('起 > 止 → 报错文案非空', () => {
    expect(validateWindow({ from: '2026-05-01', to: '2026-04-01' })).not.toBeNull();
  });

  it('空值 → 报错', () => {
    expect(validateWindow({ from: '', to: '2026-04-01' })).not.toBeNull();
    expect(validateWindow({ to: '2026-04-01' })).not.toBeNull();
  });

  it('非法格式 → 报错', () => {
    expect(validateWindow({ from: '2026/04/01', to: '2026-04-01' })).not.toBeNull();
  });

  it('合法区间（含单日窗口）→ 无错误', () => {
    expect(validateWindow({ from: '2026-04-01', to: '2026-04-01' })).toBeNull();
    expect(validateWindow({ from: '2025-12-31', to: '2026-01-01' })).toBeNull();
  });
});
