<template>
  <div class="flex flex-wrap items-center gap-2">
    <el-input
      v-model="code"
      placeholder="输入代码，如 SH600066"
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
const code = ref(store.currentCode || 'SH600066');
const quick = ['SH600066', 'SH600012', 'SH600127'];

function apply() {
  const c = code.value.trim().toUpperCase();
  if (c) void store.select(c);
}

function pick(c: string) {
  code.value = c;
  void store.select(c);
}
</script>
