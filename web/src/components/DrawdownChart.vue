<script setup lang="ts">
import { computed } from 'vue';
import LinkedChart from './LinkedChart.vue';
import { useSeriesStore } from '../stores/series';

/**
 * 回撤潜水图（规格书 §6 铁律 3）：series.type='line' + areaStyle + y 轴 max:0，
 * 数据 = bundle.drawdown（引擎已算好的负值序列，前端不重做 cummax）。
 * 与净值图同属 CHART_GROUP，靠 echarts.connect 联动，本实例不挂滑块（全页只一个可见 slider），
 * 但保留 inside 滚轮/触控缩放。
 */
const store = useSeriesStore();

const dates = computed(() => store.axisDates);
const series = computed(() => store.axisSeries('drawdown'));
const emptyHint = computed(() => (store.selectedCount === 0 ? '未选择产品' : '当前区间无回撤数据'));
</script>

<template>
  <section class="rounded-lg border border-slate-200 bg-white">
    <header class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2">
      <h2 class="text-sm font-semibold text-[#12263F]">回撤（≤0，保留负号）</h2>
      <span class="text-xs text-slate-500">与上图同组联动 · y 轴上限 0</span>
    </header>
    <div class="px-2 pb-1 pt-2">
      <LinkedChart
        :dates="dates"
        :series="series"
        :y-axis-max="0"
        :y-axis-pct-digits="2"
        area-fill
        :empty-hint="emptyHint"
        height-class="h-56 md:h-64"
      />
    </div>
  </section>
</template>
