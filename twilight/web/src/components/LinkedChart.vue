<template>
  <div ref="el" class="w-full" :style="{ height }" />
</template>

<script setup lang="ts">
import type { ECharts, EChartsOption } from 'echarts';
import { attachToGroup, readZoomRange } from '@esc-infra/portal-kit';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import echarts from '@/echarts';
import { useSeriesStore } from '@/stores/series';

const props = withDefaults(
  defineProps<{ option: EChartsOption; height?: string; trackZoom?: boolean }>(),
  { height: '16rem', trackZoom: false },
);

const el = ref<HTMLDivElement | null>(null);
const store = useSeriesStore();
let chart: ReturnType<typeof echarts.init> | null = null;
let onResize: (() => void) | null = null;

function render() {
  if (chart === null) return;
  chart.setOption(props.option, true);
}

onMounted(() => {
  if (el.value === null) return;
  chart = echarts.init(el.value);
  attachToGroup(echarts, chart as unknown as ECharts);
  render();
  if (props.trackZoom) {
    chart.on('datazoom', () => {
      const range = chart === null ? null : readZoomRange(chart as unknown as ECharts);
      if (range !== null) store.windowRange = range;
    });
  }
  onResize = () => chart?.resize();
  window.addEventListener('resize', onResize);
});

watch(() => props.option, render, { deep: true });

onBeforeUnmount(() => {
  if (onResize !== null) window.removeEventListener('resize', onResize);
  chart?.dispose();
  chart = null;
});
</script>
