<script setup lang="ts">
import { computed } from 'vue';
import type { SeriesBundle } from '../types/series';
import { DASH, annualModeLabel, fmtPctSigned, isExtrapolated, pctColorClass } from '../utils/format';

/**
 * 月度收益表（S2 冻结口径）。
 *
 * 取数：只读 bundle.monthly（契约恒 12 项/年，空月或无前期基准 = null → 渲染 '—'），
 * 年化只切 bundle.annual.linear / compound 的展示，前端不重算任何月收益。
 *
 * 排序：年份最新在前；多产品同年按产品名正序（zh 本地序），同名的兜底按 product_code 升序。
 * 移动端：外层卡片内横向滚动，年份列（及多产品时的产品列）sticky 固定。
 */
const props = withDefaults(
  defineProps<{
    bundles: readonly SeriesBundle[];
    /** code → 颜色（store.colorMap，用于产品列色点）。 */
    colors?: Record<string, string> | Map<string, string>;
    annualMode?: 'linear' | 'compound';
    /** 窗口天数（<365 天 → 年化旁标「外推值」）。 */
    windowDays?: number | null;
  }>(),
  { colors: () => new Map<string, string>(), annualMode: 'linear', windowDays: null },
);

const emit = defineEmits<{ 'update:annualMode': [mode: 'linear' | 'compound'] }>();

const showProductColumn = computed(() => props.bundles.length > 1);

function colorOf(code: string): string {
  const bag = props.colors;
  if (bag instanceof Map) return bag.get(code) ?? '#5B6673';
  return bag[code] ?? '#5B6673';
}

interface MonthlyRowView {
  key: string;
  year: number;
  code: string;
  name: string;
  color: string;
  months: (number | null)[];
  annualTotal: number | null;
}

/** 行源：bundle × monthly 行，按「年降序 → 名称正序 → 代码升序」排。 */
const rows = computed<MonthlyRowView[]>(() => {
  const flat: MonthlyRowView[] = [];
  for (const bundle of props.bundles) {
    if (bundle.status !== 'ok') continue;
    for (const row of bundle.monthly) {
      flat.push({
        key: `${bundle.code}-${row.year}`,
        year: row.year,
        code: bundle.code,
        name: bundle.name,
        color: colorOf(bundle.code),
        months: row.returns.slice(0, 12),
        annualTotal: row.annual_total,
      });
    }
  }
  return flat.sort((a, b) => {
    if (a.year !== b.year) return b.year - a.year;
    const byName = a.name.localeCompare(b.name, 'zh-Hans-CN');
    if (byName !== 0) return byName;
    return a.code < b.code ? -1 : a.code > b.code ? 1 : 0;
  });
});

const monthHeaders = computed(() => Array.from({ length: 12 }, (_, i) => `${i + 1}月`));

/** 每个产品的窗口年化（只取 bundle.annual[mode]，不重算）。 */
const annualByProduct = computed(() =>
  props.bundles
    .filter((b) => b.status === 'ok')
    .map((b) => ({
      code: b.code,
      name: b.name,
      color: colorOf(b.code),
      value: props.annualMode === 'linear' ? b.annual.linear : b.annual.compound,
    })),
);

const extrapolated = computed(() => isExtrapolated(props.windowDays));

/** 空态与无数据产品的状态提示（status !== 'ok' 时给出原因，不发额外请求）。 */
const skipped = computed(() => props.bundles.filter((b) => b.status !== 'ok'));

function cell(v: number | null): string {
  return v === null ? DASH : fmtPctSigned(v);
}
</script>

<template>
  <section class="rounded-lg border border-slate-200 bg-white">
    <header class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2">
      <h2 class="text-sm font-semibold text-[#12263F]">月度收益</h2>
      <div class="flex items-center gap-2">
        <div class="flex items-center gap-1 text-xs" role="group" aria-label="年化口径">
          <button
            type="button"
            class="rounded border px-2 py-0.5"
            :class="annualMode === 'linear' ? 'border-[#2F5D8A] bg-[#2F5D8A] text-white' : 'border-slate-200 bg-white text-slate-600'"
            :aria-pressed="annualMode === 'linear'"
            @click="emit('update:annualMode', 'linear')"
          >
            线性
          </button>
          <button
            type="button"
            class="rounded border px-2 py-0.5"
            :class="annualMode === 'compound' ? 'border-[#2F5D8A] bg-[#2F5D8A] text-white' : 'border-slate-200 bg-white text-slate-600'"
            :aria-pressed="annualMode === 'compound'"
            @click="emit('update:annualMode', 'compound')"
          >
            复合
          </button>
        </div>
        <span class="text-xs text-slate-500">口径：{{ annualModeLabel(annualMode) }}</span>
      </div>
    </header>

    <!-- 移动端卡片内横滚 + 固定年份/产品列 -->
    <div class="overflow-x-auto">
      <table class="w-full min-w-[860px] border-collapse text-xs">
        <thead class="bg-slate-50 text-slate-500">
          <tr>
            <th class="sticky left-0 z-10 bg-slate-50 px-2 py-1.5 text-left font-medium">年份</th>
            <th v-if="showProductColumn" class="sticky left-[52px] z-10 bg-slate-50 px-2 py-1.5 text-left font-medium">
              产品
            </th>
            <th v-for="m in monthHeaders" :key="m" class="px-1.5 py-1.5 text-right font-medium">{{ m }}</th>
            <th class="px-2 py-1.5 text-right font-medium">全年</th>
          </tr>
        </thead>
        <tbody class="font-num">
          <tr v-for="row in rows" :key="row.key" class="border-t border-slate-50">
            <td class="sticky left-0 z-10 bg-white px-2 py-1 text-left text-[#12263F]">{{ row.year }}</td>
            <td v-if="showProductColumn" class="sticky left-[52px] z-10 bg-white px-2 py-1 text-left">
              <span class="flex items-center gap-1.5">
                <i class="h-2 w-2 shrink-0 rounded-full" :style="{ backgroundColor: row.color }" />
                <span class="max-w-[140px] truncate">{{ row.name }}</span>
              </span>
            </td>
            <td
              v-for="(v, i) in row.months"
              :key="`${row.key}-${i}`"
              class="px-1.5 py-1 text-right"
              :class="pctColorClass(v)"
            >
              {{ cell(v) }}
            </td>
            <td class="px-2 py-1 text-right font-semibold" :class="pctColorClass(row.annualTotal)">
              {{ cell(row.annualTotal) }}
            </td>
          </tr>
          <tr v-if="rows.length === 0">
            <td :colspan="showProductColumn ? 15 : 14" class="px-3 py-4 text-center text-slate-400">
              当前窗口无月度数据
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <footer class="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-100 px-3 py-2 text-xs text-slate-500">
      <span v-for="item in annualByProduct" :key="item.code" class="flex items-center gap-1.5">
        <i class="h-2 w-2 rounded-full" :style="{ backgroundColor: item.color }" />
        <span>{{ item.name }}</span>
        <span class="font-num" :class="pctColorClass(item.value)">
          年化{{ fmtPctSigned(item.value) }}
        </span>
        <span v-if="extrapolated" class="rounded bg-amber-50 px-1 text-amber-700">外推值</span>
      </span>
      <span v-if="skipped.length" class="text-slate-400">
        无月度数据产品：{{ skipped.map((s) => `${s.name}(${s.status})`).join('、') }}
      </span>
    </footer>
  </section>
</template>
