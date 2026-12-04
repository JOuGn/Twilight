<script setup lang="ts">
import { computed } from 'vue';
import LinkedChart from './LinkedChart.vue';
import { useSeriesStore } from '../stores/series';

/**
 * 净值/收益率图（规格书 §6 的 LinkedChart 实例，页内唯一可见滑块的承担者）。
 * 序列取自 store.axisSeries('return') = cumReturnNormalized 窗口起点重定基（基日 0%）；
 * 组件自身不发任何请求，缩放只写 store.windowRange。
 */
const store = useSeriesStore();

const dates = computed(() => store.axisDates);
const series = computed(() => store.axisSeries('return'));
const emptyHint = computed(() =>
  store.selectedCount === 0 ? '未选择产品' : '所选产品在当前区间无有效净值点',
);
const bounds = computed(() => store.windowDateBounds);
</script>

<template>
  <section class="rounded-lg border border-slate-200 bg-white">
    <header class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2">
      <h2 class="text-sm font-semibold text-[#12263F]">累计收益率（窗口起点重定基 0%）</h2>
      <span class="font-num text-xs text-slate-500">
        {{ bounds ? `${bounds[0]} → ${bounds[1]}` : '—' }} · 拖动/滚轮零请求
      </span>
    </header>
    <div class="px-2 pb-1 pt-2">
      <LinkedChart
        :dates="dates"
        :series="series"
        with-slider
        sync-window
        :empty-hint="emptyHint"
        height-class="h-64 md:h-80"
      />
    </div>
  </section>
</template>
