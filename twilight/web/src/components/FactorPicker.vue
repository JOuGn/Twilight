<template>
  <div class="flex flex-wrap items-center gap-3">
    <span class="text-xs text-slate-500">因子</span>
    <el-checkbox-group :model-value="store.activeFactors" @update:model-value="onChange">
      <el-checkbox v-for="k in store.factorKeys" :key="k" :value="k" :label="k" />
    </el-checkbox-group>
    <span v-if="store.factorKeys.length === 0" class="text-xs text-slate-400">（先选股票）</span>
  </div>
</template>

<script setup lang="ts">
import { useSeriesStore } from '@/stores/series';

const store = useSeriesStore();

function onChange(next: unknown) {
  const wanted = Array.isArray(next) ? (next as string[]) : [];
  for (const k of [...store.activeFactors]) {
    if (!wanted.includes(k)) store.toggleFactor(k);
  }
  for (const k of wanted) {
    if (!store.activeFactors.includes(k)) store.toggleFactor(k);
  }
}
</script>
