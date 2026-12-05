<template>
  <section class="rounded-lg border border-slate-200 bg-white p-3">
    <header class="mb-2 flex items-center justify-between">
      <h2 class="text-sm font-medium text-slate-700">净值 / 收益率</h2>
      <span class="text-xs text-slate-400">拖动缩放联动全部图表</span>
    </header>
    <LinkedChart :option="option" height="18rem" track-zoom />
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import LinkedChart from './LinkedChart.vue';
import { withBase } from '@/utils/chartTheme';
import { useSeriesStore } from '@/stores/series';

const store = useSeriesStore();

const option = computed(() => {
  const pack = store.current;
  if (pack === null) return withBase({});
  return withBase({
    legend: { top: 0, textStyle: { fontSize: 11 } },
    xAxis: { type: 'category', data: pack.dates },
    yAxis: [
      { type: 'value', name: '净值', scale: true },
      { type: 'value', name: '收益率', scale: true, splitLine: { show: false } },
    ],
    series: [
      {
        name: '净值',
        type: 'line',
        showSymbol: false,
        data: pack.nav,
        lineStyle: { width: 1.5 },
      },
      {
        name: '累计收益率',
        type: 'line',
        yAxisIndex: 1,
        showSymbol: false,
        data: pack.ret,
        lineStyle: { width: 1, type: 'dashed' },
      },
    ],
  });
});
</script>
