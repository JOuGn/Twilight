import { describe, expect, it } from 'vitest';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
import MonthlyTable from '../src/components/MonthlyTable.vue';
import { makeBundle } from './helpers';
import type { MonthlyRow, SeriesBundle } from '../src/types/series';

/** SSR 字符串渲染：无 jsdom / test-utils，零额外依赖。 */
function render(props: {
  bundles: SeriesBundle[];
  colors?: Map<string, string>;
  annualMode?: 'linear' | 'compound';
  windowDays?: number | null;
}): Promise<string> {
  return renderToString(createSSRApp(MonthlyTable, props as Record<string, unknown>));
}

function monthRow(year: number, values: (number | null)[], annualTotal: number | null): MonthlyRow {
  const returns: (number | null)[] = values.slice(0, 12);
  while (returns.length < 12) returns.push(null);
  return { year, returns, annual_total: annualTotal };
}

const MIXED: SeriesBundle = {
  ...makeBundle('A1', { name: '安盈一号' }),
  monthly: [monthRow(2024, [0.01, 0.02], 0.0302), monthRow(2025, [0.0123, null, -0.0456, 0], null)],
};

const OTHER: SeriesBundle = {
  ...makeBundle('B2', { name: '宝盈二号' }),
  monthly: [monthRow(2025, [0.005, -0.01], 0.004)],
};

describe('MonthlyTable 渲染口径', () => {
  it('空月与无基准年度渲染 —（不补 0）', async () => {
    const html = await render({ bundles: [MIXED], windowDays: 1000 });
    // 2024 行 10 个空月 + 2025 行 9 个空月与 1 个无基准全年 = 20 个 '—'
    expect((html.match(/—/g) ?? []).length).toBeGreaterThanOrEqual(20);
    // 全表只允许出现一次 0.00%（即 2025 年 4 月的真实 0 收益），缺失月绝不落 0。
    expect((html.match(/0\.00%/g) ?? []).length).toBe(1);
  });

  it('正负号与涨跌色：正红带 +、负绿带 -、零灰', async () => {
    const html = await render({ bundles: [MIXED], windowDays: 1000 });
    expect(html).toContain('+1.23%');
    expect(html).toContain('-4.56%');
    expect(html).toContain('0.00%');
    expect(html).toContain('text-red-600');
    expect(html).toContain('text-green-700');
    expect(html).toContain('text-slate-400');
  });

  it('单产品不显示产品列，多产品显示', async () => {
    const single = await render({ bundles: [MIXED], windowDays: 1000 });
    const multi = await render({
      bundles: [MIXED, OTHER],
      colors: new Map([
        ['A1', '#2F5D8A'],
        ['B2', '#4F7B72'],
      ]),
      windowDays: 1000,
    });
    expect(single).not.toContain('left-[52px]');
    expect(multi).toContain('left-[52px]');
    expect(/产品\s*<\/th>/.test(multi)).toBe(true);
    expect(multi).toContain('#2F5D8A');
  });

  it('年份最新在前', async () => {
    const html = await render({ bundles: [MIXED], windowDays: 1000 });
    const body = html.slice(0, html.indexOf('</tbody>'));
    expect(body.indexOf('>2025<')).toBeLessThan(body.indexOf('>2024<'));
  });

  it('多产品同年按产品名正序（入参乱序也重排）', async () => {
    const html = await render({
      bundles: [OTHER, MIXED],
      colors: new Map([
        ['A1', '#2F5D8A'],
        ['B2', '#4F7B72'],
      ]),
      windowDays: 1000,
    });
    const body = html.slice(0, html.indexOf('</tbody>'));
    expect(body.indexOf('安盈一号')).toBeLessThan(body.indexOf('宝盈二号'));
    expect(body.indexOf('>2025<')).toBeLessThan(body.indexOf('>2024<'));
  });

  it('年化切换只改 annual 展示值（线性默认 / 复合）', async () => {
    const bundle = { ...makeBundle('C3', { name: '诚盈三号', annual: { linear: 0.1234, compound: 0.135 } }) };
    const linear = await render({ bundles: [bundle], annualMode: 'linear', windowDays: 1000 });
    const compound = await render({ bundles: [bundle], annualMode: 'compound', windowDays: 1000 });
    expect(linear).toContain('+12.34%');
    expect(linear).not.toContain('+13.50%');
    expect(compound).toContain('+13.50%');
    expect(compound).not.toContain('+12.34%');
  });

  it('窗口 <365 天旁标「外推值」，跨年内不再标', async () => {
    const short = await render({ bundles: [MIXED], windowDays: 200 });
    const long = await render({ bundles: [MIXED], windowDays: 400 });
    expect(short).toContain('外推值');
    expect(long).not.toContain('外推值');
  });

  it('status ≠ ok 的产品不产行，只在页脚给出原因', async () => {
    const empty = { ...makeBundle('D4', { name: '无数据产品', status: 'no_data' }), monthly: [] };
    const html = await render({ bundles: [MIXED, empty], windowDays: 1000 });
    expect(html).toContain('no_data');
    expect(html).toContain('无数据产品');
    expect(html).toContain('安盈一号');
    expect(html).not.toContain('当前窗口无月度数据');
  });
});
