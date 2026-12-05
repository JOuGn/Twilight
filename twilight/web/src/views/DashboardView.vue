<template>
  <div class="mx-auto max-w-6xl space-y-3 p-3 md:p-4">
    <div class="rounded-lg border border-slate-200 bg-white p-3">
      <div class="grid gap-3 md:grid-cols-12 md:items-center">
        <div class="md:col-span-6"><StockPicker /></div>
        <div class="md:col-span-6"><FactorPicker /></div>
      </div>
      <p v-if="store.error" class="mt-2 text-xs text-red-600">{{ store.error }}</p>
    </div>
    <template v-if="store.current">
      <div class="grid gap-3 md:grid-cols-12">
        <div class="space-y-3 md:col-span-9">
          <NavChart />
          <DrawdownChart />
          <FactorChart v-for="f in store.activeFactors" :key="f" :factor="f" />
        </div>
        <div class="md:col-span-3">
          <MetricsTable />
        </div>
      </div>
    </template>
    <div v-else class="rounded-lg border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
      选择股票后展示联动图表
    </div>
  </div>
</template>

<script setup lang="ts">
import DrawdownChart from '@/components/DrawdownChart.vue';
import FactorChart from '@/components/FactorChart.vue';
import FactorPicker from '@/components/FactorPicker.vue';
import MetricsTable from '@/components/MetricsTable.vue';
import NavChart from '@/components/NavChart.vue';
import StockPicker from '@/components/StockPicker.vue';
import { useSeriesStore } from '@/stores/series';

const store = useSeriesStore();
if (store.currentCode === '') void store.select('600519.SH');
</script>
