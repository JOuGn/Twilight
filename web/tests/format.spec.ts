import { describe, expect, it } from 'vitest';
import {
  DASH,
  annualModeLabel,
  fmtNav,
  fmtPctAxisSigned,
  fmtPctSigned,
  isExtrapolated,
  pctColorClass,
} from '../src/utils/format';

describe('格式化口径（S2 冻结）', () => {
  it('带号百分比：正 + / 负 - / 零无号 / 空 —', () => {
    expect(fmtPctSigned(0.012345)).toBe('+1.23%');
    expect(fmtPctSigned(-0.0456)).toBe('-4.56%');
    expect(fmtPctSigned(0)).toBe('0.00%');
    expect(fmtPctSigned(null)).toBe(DASH);
    expect(fmtPctSigned(undefined)).toBe(DASH);
    expect(fmtPctSigned(Number.NaN)).toBe(DASH);
  });

  it('极小负值不得被四舍五入成 0.00%（保留负号语义）', () => {
    expect(fmtPctSigned(-0.00001)).toBe('-0.00%');
    expect(fmtPctSigned(-0.00001, 4)).toBe('-0.0010%');
  });

  it('回撤轴刻度：2 位小数保留负号，0 不带号', () => {
    expect(fmtPctAxisSigned(-0.002, 2)).toBe('-0.20%');
    expect(fmtPctAxisSigned(0, 2)).toBe('0%');
    expect(fmtPctAxisSigned(0.08, 0)).toBe('+8%');
    expect(fmtPctAxisSigned(-0.0001, 2)).toBe('-0.01%');
    expect(fmtPctAxisSigned(-0.000001, 2)).toBe('0%');
  });

  it('涨跌色类：正红 / 负绿 / 零灰 / 空灰', () => {
    expect(pctColorClass(0.02)).toBe('text-red-600');
    expect(pctColorClass(-0.02)).toBe('text-green-700');
    expect(pctColorClass(0)).toBe('text-slate-400');
    expect(pctColorClass(null)).toBe('text-slate-400');
  });

  it('净值 4 位小数与外推值阈值', () => {
    expect(fmtNav(1.31255)).toBe('1.3126');
    expect(fmtNav(null)).toBe(DASH);
    expect(isExtrapolated(364)).toBe(true);
    expect(isExtrapolated(365)).toBe(false);
    expect(isExtrapolated(null)).toBe(false);
    expect(annualModeLabel('linear')).toBe('线性');
    expect(annualModeLabel('compound')).toBe('复合');
  });
});
