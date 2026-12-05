<template>
  <section class="rounded-lg border border-slate-200 bg-white p-3">
    <header class="mb-2 flex items-center justify-between">
      <h2 class="text-sm font-medium text-slate-700">窗口指标</h2>
      <span class="text-xs text-slate-500">{{ rangeLabel }}</span>
    </header>
    <el-table :data="rows" size="small" border>
      <el-table-column prop="name" label="指标" width="140" />
      <el-table-column prop="value" label="值" />
    </el-table>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useSeriesStore } from '@/stores/series';

const store = useSeriesStore();

const windowSlice = computed(() => {
  const pack = store.current;
  if (pack === null) return null;
  const n = pack.dates.length;
  const [a, b] = store.windowRange;
  const i = Math.max(0, Math.min(n - 1, Math.floor((a / 100) * n)));
  const j = Math.max(i + 1, Math.min(n, Math.ceil((b / 100) * n)));
  return {
    dates: pack.dates.slice(i, j),
    nav: pack.nav.slice(i, j),
    ret: pack.ret.slice(i, j),
    turnover: (pack.factors['turnover'] ?? []).slice(i, j),
  };
});

const rangeLabel = computed(() => {
  const w = windowSlice.value;
  return w === null ? '—' : `${w.dates[0]} → ${w.dates[w.dates.length - 1]}（${w.dates.length} 日）`;
});

function pct(v: number): string {
  return `${(v * 100).toFixed(2)}%`;
}

const rows = computed(() => {
  const w = windowSlice.value;
  if (w === null) return [];
  const navs = w.nav.filter((v): v is number => v !== null);
  if (navs.length < 2) return [];
  const rets = w.ret.filter((v): v is number => v !== null);
  const total = navs[navs.length - 1] / navs[0] - 1;
  const years = Math.max(w.dates.length / 252, 1 / 252);
  const annual = Math.pow(1 + total, 1 / years) - 1;
  const mean = rets.reduce((a, b) => a + b, 0) / Math.max(rets.length, 1);
  const variance = rets.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(rets.length, 1);
  const vol = Math.sqrt(variance * 252);
  let peak = -Infinity;
  let mdd = 0;
  for (const v of navs) {
    peak = Math.max(peak, v);
    mdd = Math.min(mdd, v / peak - 1);
  }
  const turnover = w.turnover.filter((v): v is number => v !== null);
  const turnoverMean = turnover.length ? turnover.reduce((a, b) => a + b, 0) / turnover.length : 0;
  return [
    { name: '区间收益率', value: pct(total) },
    { name: '年化收益', value: pct(annual) },
    { name: '最大回撤', value: pct(mdd) },
    { name: '年化波动', value: pct(vol) },
    { name: '换手均值', value: turnoverMean.toFixed(3) },
  ];
});
</script>
