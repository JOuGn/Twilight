import { beforeEach, describe, expect, it } from 'vitest';
import {
  CHART_GROUP,
  CHART_PALETTE,
  MAX_SELECTED_PRODUCTS,
  assignColors,
  colorSlots,
  resetColorSlots,
  withAlpha,
} from '../src/utils/chartTheme';

beforeEach(() => {
  resetColorSlots();
});

describe('chartTheme 令牌', () => {
  it('CHART_GROUP 恒为 dashboard（规格书 §6）', () => {
    expect(CHART_GROUP).toBe('dashboard');
  });

  it('六色顺序逐项冻结', () => {
    expect([...CHART_PALETTE]).toEqual([
      '#2F5D8A',
      '#4F7B72',
      '#8A6D3B',
      '#7A4E57',
      '#5B6673',
      '#6B5E85',
    ]);
    expect(MAX_SELECTED_PRODUCTS).toBe(6);
  });

  it('同一活动集合重复分配结果一致（确定性，非哈希偶然）', () => {
    const codes = ['A3', 'A1', 'A2'];
    const first = assignColors(codes);
    const second = assignColors(codes);
    expect([...second.entries()]).toEqual([...first.entries()]);
  });

  it('新增产品不改动已选颜色', () => {
    const before = assignColors(['A1', 'A2', 'A3']);
    const after = assignColors(['A1', 'A2', 'A3', 'A4']);
    for (const code of ['A1', 'A2', 'A3']) {
      expect(after.get(code)).toBe(before.get(code));
    }
    expect(after.get('A4')).toBe(CHART_PALETTE[3]);
  });

  it('删除后新增只取空闲槽，已选者不动', () => {
    const base = assignColors(['A1', 'A2', 'A3', 'A4', 'A5']);
    assignColors(['A1', 'A3', 'A4', 'A5']); // 移除 A2 → 槽位 1 空出
    const withNew = assignColors(['A1', 'A3', 'A4', 'A5', 'A6']);
    for (const code of ['A1', 'A3', 'A4', 'A5']) {
      expect(withNew.get(code)).toBe(base.get(code));
    }
    expect(withNew.get('A6')).toBe(CHART_PALETTE[1]); // 复用 A2 腾出的槽
    expect(withNew.get('A6')).not.toBe(withNew.get('A1'));
  });

  it('回选曾有产品时只腾挪未选中者的槽', () => {
    assignColors(['A1', 'A2']);
    assignColors(['A2', 'A3']); // A1 出局，A3 顶替其槽（最小空闲槽 0）
    const back = assignColors(['A2', 'A3', 'A1']);
    expect(back.get('A2')).toBe(CHART_PALETTE[1]);
    expect(back.get('A3')).toBe(CHART_PALETTE[0]);
    expect(back.get('A1')).toBe(CHART_PALETTE[2]);
    expect(new Set(back.values()).size).toBe(3);
  });

  it('越界入参截断到 6 且槽位一一对应', () => {
    const seven = assignColors(['A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7']);
    expect(seven.size).toBe(MAX_SELECTED_PRODUCTS);
    expect(colorSlots().filter((s) => s !== null)).toHaveLength(MAX_SELECTED_PRODUCTS);
    expect(new Set(seven.values()).size).toBe(MAX_SELECTED_PRODUCTS);
  });

  it('withAlpha 供面积低透明填充', () => {
    expect(withAlpha('#2F5D8A', 0.12)).toBe('rgba(47, 93, 138, 0.12)');
    expect(withAlpha('#fff', 0.5)).toBe('rgba(255, 255, 255, 0.5)');
  });
});
