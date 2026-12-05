<template>
  <section class="rounded-lg border border-slate-200 bg-white p-3">
    <header class="mb-2 flex items-center justify-between">
      <h2 class="text-sm font-medium text-slate-700">因子 · {{ factor }}</h2>
    </header>
    <LinkedChart :option="option" height="10rem" />
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import LinkedChart from './LinkedChart.vue';
import { withBase } from '@/utils/chartTheme';
import { useSeriesStore } from '@/stores/series';

const props = defineProps<{ factor: string }>();
const store = useSeriesStore();

const option = computed(() => {
  const pack = store.current;
  if (pack === null) return withBase({});
  const data = pack.factors[props.factor] ?? [];
  return withBase({
    xAxis: { type: 'category', data: pack.dates },
    yAxis: { type: 'value', scale: true },
    series: [{ name: props.factor, type: 'line', showSymbol: false, data }],
  });
});
</script>
