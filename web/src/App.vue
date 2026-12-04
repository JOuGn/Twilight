<script setup lang="ts">
// 骨架期外壳：只承担布局与路由出口。§7 的顶栏筛选器与图表区在下一步落到 DashboardView。
</script>

<template>
  <div class="min-h-full flex flex-col">
    <header class="h-14 shrink-0 border-b border-slate-200 bg-white px-4 flex items-center gap-3">
      <span class="text-base font-semibold">基金业绩看板</span>
      <span class="text-xs text-slate-500">M4 / S2 交互层（mock 数据）</span>
    </header>
    <main class="flex-1 p-4">
      <RouterView />
    </main>
  </div>
</template>
