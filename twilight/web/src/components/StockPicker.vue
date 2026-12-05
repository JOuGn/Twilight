<template>
  <div class="flex flex-wrap items-center gap-2">
    <el-input
      v-model="code"
      placeholder="输入代码，如 600519.SH"
      class="!w-56"
      clearable
      @keyup.enter="apply"
    />
    <el-button type="primary" :loading="store.loading" @click="apply">加载</el-button>
    <el-button v-for="c in quick" :key="c" size="small" @click="pick(c)">{{ c }}</el-button>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { useSeriesStore } from '@/stores/series';

const store = useSeriesStore();
const code = ref(store.currentCode || '600519.SH');
const quick = ['600519.SH', '000001.SZ', '510300.SH'];

function apply() {
  const c = code.value.trim().toUpperCase();
  if (c) void store.select(c);
}

function pick(c: string) {
  code.value = c;
  void store.select(c);
}
</script>
