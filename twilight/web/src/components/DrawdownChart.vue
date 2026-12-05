<template>
  <section class="rounded-lg border border-slate-200 bg-white p-3">
    <header class="mb-2 flex items-center justify-between">
      <h2 class="text-sm font-medium text-slate-700">回撤潜水图</h2>
      <span class="text-xs text-slate-400">y 轴上限 0</span>
    </header>
    <LinkedChart :option="option" height="12rem" />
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
    xAxis: { type: 'category', data: pack.dates },
    yAxis: { type: 'value', max: 0, axisLabel: { formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
    series: [
      {
        name: '回撤',
        type: 'line',
        showSymbol: false,
        data: store.drawdown,
        areaStyle: { opacity: 0.25 },
        lineStyle: { color: '#dc2626', width: 1 },
        itemStyle: { color: '#dc2626' },
      },
    ],
  });
});
</script>
