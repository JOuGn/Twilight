<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import type { EChartsType } from 'echarts/core';
import { LineChart } from 'echarts/charts';
import {
  AxisPointerComponent,
  DataZoomInsideComponent,
  DataZoomSliderComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components';
import { connect, dispose, init, use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { useSeriesStore } from '../stores/series';
import type { ChartSeries } from '../stores/series';
import {
  CHART_GROUP,
  CHART_THEME,
  baseOption,
  categoryAxisOption,
  valueAxisOption,
  withAlpha,
} from '../utils/chartTheme';
import { fmtPctAxisSigned, fmtPctSigned } from '../utils/format';

/**
 * 联动图表宿主（规格书 §6）：ECharts 原生 chart.group + echarts.connect，不引任何联动插件。
 *
 * 三条铁律落地：
 *   1. x 轴恒为 type:'category' + 父级传入的共享 dates（多产品并集），缺失点 = null 不连线；
 *   2. connect 后 dataZoom 在组内自动广播，本组件不手写任何跨图同步；
 *   3. 回撤图由父级传 yAxisMax=0 + areaFill 完成（本组件不区分图种语义）。
 *
 * 页面唯一可见滑块：withSlider 只在一个实例上为 true，其余实例仅 inside（滚轮/触控）。
 * 窗口回写：syncWindow 实例把 dataZoom 百分比写回 store.windowRange（图表不自己取数）。
 */
const props = withDefaults(
  defineProps<{
    dates: readonly string[];
    series: readonly ChartSeries[];
    /** 是否挂可见滑块（全页仅一处为 true）。 */
    withSlider?: boolean;
    /** 是否负责「store 窗口 → 图表」与「图表 → store 窗口」双向同步。 */
    syncWindow?: boolean;
    /** y 轴上限（回撤图 = 0）。 */
    yAxisMax?: number | null;
    /** y 轴刻度小数位（回撤图 2 位，否则小回撤会被四舍五入成 0%）。 */
    yAxisPctDigits?: number;
    /** 面积填充（回撤潜水图）。 */
    areaFill?: boolean;
    /** 图例。 */
    showLegend?: boolean;
    /** 空态提示（status !== 'ok' 或轴为空）。 */
    emptyHint?: string;
    /** 容器高度 class。 */
    heightClass?: string;
  }>(),
  {
    withSlider: false,
    syncWindow: false,
    yAxisMax: null,
    yAxisPctDigits: 0,
    areaFill: false,
    showLegend: true,
    emptyHint: '',
    heightClass: 'h-72',
  },
);

const store = useSeriesStore();
const host = ref<HTMLElement | null>(null);
const chart = shallowRef<EChartsType | null>(null);
const isEmpty = ref(props.series.length === 0 || props.dates.length === 0);

/** 抑制「store → 图表」回灌时再次触发 datazoom 事件。 */
let applyingFromStore = false;
let observer: ResizeObserver | null = null;

use([
  LineChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  AxisPointerComponent,
  DataZoomInsideComponent,
  DataZoomSliderComponent,
  MarkLineComponent,
  CanvasRenderer,
]);

function buildOption(): Record<string, unknown> {
  const option: Record<string, unknown> = {
    ...baseOption(props.withSlider, props.syncWindow ? store.windowRange : undefined),
    grid: {
      left: CHART_THEME.grid.left,
      right: CHART_THEME.grid.right,
      top: props.showLegend ? CHART_THEME.grid.top : 18,
      bottom: props.withSlider ? 46 : 24,
      containLabel: true,
    },
    xAxis: categoryAxisOption(props.dates),
    yAxis: valueAxisOption({
      max: props.yAxisMax === null ? undefined : props.yAxisMax,
      // 回撤轴：负号与 0 同时可见；其他图自动。
      axisLabel: {
        color: CHART_THEME.textSecondary,
        fontSize: CHART_THEME.fontSize,
        fontFamily: CHART_THEME.numericFontFamily,
        formatter: (v: number) => fmtPctAxisSigned(v, props.yAxisPctDigits),
      },
    }),
    series: props.series.map((s) => ({
      name: s.name,
      type: 'line',
      symbol: 'none',
      // 缺失点不连线（契约「缺失只能 null，禁止补 0」）。
      connectNulls: false,
      lineStyle: { width: 1.6, color: s.color },
      itemStyle: { color: s.color },
      areaStyle: props.areaFill
        ? { color: withAlpha(s.color, CHART_THEME.areaOpacity), origin: 'end' }
        : undefined,
      emphasis: { focus: 'series' },
      data: s.data.slice(),
    })),
  };
  if (props.showLegend) {
    option.legend = {
      top: 2,
      left: 0,
      icon: 'roundRect',
      itemWidth: 10,
      itemHeight: 3,
      textStyle: { color: CHART_THEME.textPrimary, fontSize: CHART_THEME.fontSize },
      data: props.series.map((s) => s.name),
    };
  }
  option.tooltip = {
    ...(option.tooltip as Record<string, unknown>),
    valueFormatter: (v: unknown) => (typeof v === 'number' ? fmtPctSigned(v) : '—'),
  };
  return option;
}

function currentPercent(): [number, number] {
  const instance = chart.value;
  if (!instance) return [0, 100];
  const opt = instance.getOption() as { dataZoom?: { start?: number; end?: number }[] } | undefined;
  const dz = opt?.dataZoom?.[0];
  return [dz?.start ?? 0, dz?.end ?? 100];
}

/** 百分比等值判定阈值：远小于一个刻度（261 点轴上 1 点 ≈ 0.38%），只吞浮点回声。 */
const PERCENT_EPS = 0.05;

function samePercent(a: readonly [number, number], b: readonly [number, number]): boolean {
  return Math.abs(a[0] - b[0]) <= PERCENT_EPS && Math.abs(a[1] - b[1]) <= PERCENT_EPS;
}

function applyWindow(start: number, end: number): void {
  const instance = chart.value;
  if (!instance) return;
  applyingFromStore = true;
  instance.dispatchAction({ type: 'dataZoom', start, end });
  queueMicrotask(() => {
    applyingFromStore = false;
  });
}

function onZoom(): void {
  if (applyingFromStore || !props.syncWindow) return;
  const [start, end] = currentPercent();
  // 回声抑制：setOption 回灌或 connect 广播带来的等值事件不再写 store（否则触发递归更新）。
  if (samePercent(store.windowRange, [start, end])) return;
  store.setWindowPercent(start, end);
}

function render(): void {
  const instance = chart.value;
  if (!instance) return;
  isEmpty.value = props.series.length === 0 || props.dates.length === 0;
  if (isEmpty.value) return;
  // notMerge=false + replaceMerge:'series'：轴/序列换掉，dataZoom 留在 option 里按 store 现值给定，
  // 因此重渲染不会把滑块弹回 0–100，也不会回灌出第二次事件。
  applyingFromStore = true;
  instance.setOption(buildOption(), { replaceMerge: ['series'] });
  queueMicrotask(() => {
    applyingFromStore = false;
  });
}

onMounted(() => {
  const el = host.value;
  if (!el) return;
  const instance = init(el, undefined, { renderer: 'canvas' });
  instance.group = CHART_GROUP;
  connect(CHART_GROUP);
  instance.on('datazoom', onZoom);
  chart.value = instance;
  render();
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => chart.value?.resize());
    observer.observe(el);
  }
});

onBeforeUnmount(() => {
  observer?.disconnect();
  observer = null;
  const instance = chart.value;
  if (instance) dispose(instance);
  chart.value = null;
});

watch(
  () => [props.dates.length, props.series.map((s) => s.code).join(','), props.series] as const,
  () => render(),
  { deep: false },
);

watch(
  () => store.windowRange,
  ([start, end]) => {
    if (!props.syncWindow) return;
    if (samePercent(currentPercent(), [start, end])) return; // 已经就是这个位置，不再 dispatch
    applyWindow(start, end);
  },
);
</script>

<template>
  <div class="relative w-full" :class="heightClass">
    <div ref="host" class="h-full w-full" />
    <p
      v-if="isEmpty"
      class="pointer-events-none absolute inset-0 flex items-center justify-center text-xs text-slate-400"
    >
      {{ emptyHint || '暂无可绘序列' }}
    </p>
  </div>
</template>
