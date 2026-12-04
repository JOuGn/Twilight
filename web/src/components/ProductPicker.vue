<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { MAX_SELECTED_PRODUCTS } from '../utils/chartTheme';
import { useSeriesStore } from '../stores/series';
import type { ProductItem } from '../types/series';

/**
 * 产品选择器：可搜索多选 chips（上限 6 只）。
 *
 * 冻结口径落地：
 *   - 第 7 只：就地 ElMessage 提示，已选集合不变，且不调用 store → 不发任何请求；
 *   - 键盘 ↓/↑/Enter/Esc：由 el-select 内建 keydown 处理（navigateOptions / selectOption / esc 关闭），不另写；
 *   - 下拉选后保持打开：multiple 模式原生保持展开，配合 reserve-keyword 保留搜索词；
 *   - 搜索为本地过滤（filterable，不开 remote）→ 输入过程零请求。
 */
const store = useSeriesStore();

/** el-select 的本地镜像：被拒时回写为 store 现值，保证「已选不变」。 */
const model = ref<string[]>([...store.selectedCodes]);

watch(
  () => store.selectedCodes,
  (codes) => {
    model.value = [...codes];
  },
  { deep: true },
);

const options = computed<ProductItem[]>(() => store.products?.items ?? []);

/** 已选产品的 chips（含配色，配色由 store.colorMap 稳定分配）。 */
const chips = computed(() =>
  [...store.selectedCodes]
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
    .map((code) => ({
      code,
      name:
        store.bundles.get(code)?.name ??
        options.value.find((o) => o.product_code === code)?.product_name ??
        code,
      color: store.colorMap.get(code) ?? '#5B6673',
    })),
);

function onChange(next: string[]): void {
  if (next.length > MAX_SELECTED_PRODUCTS) {
    ElMessage.warning(`最多同屏 ${MAX_SELECTED_PRODUCTS} 只产品，请先取消一只再添加`);
    model.value = [...store.selectedCodes]; // 已选不变
    return; // 不写 store → 不发请求
  }
  void store.setSelectedCodes(next);
}

function removeChip(code: string): void {
  void store.toggleProduct(code);
}

/** 键盘在 chips 行上的等价入口（Enter/Space 移除当前 chip）。 */
function onChipKeydown(event: KeyboardEvent, code: string): void {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    removeChip(code);
  }
}
</script>

<template>
  <div class="flex min-w-0 flex-1 flex-col gap-2">
    <div class="flex items-center gap-2">
      <el-select
        v-model="model"
        multiple
        filterable
        clearable
        :reserve-keyword="true"
        :multiple-limit="0"
        placeholder="搜索产品名称或代码（可多选，最多 6 只）"
        class="w-full max-w-[520px]"
        @change="onChange"
      >
        <el-option
          v-for="item in options"
          :key="item.product_code"
          :label="`${item.product_name} ${item.product_code}`"
          :value="item.product_code"
        >
          <span class="flex items-center gap-2">
            <i
              class="inline-block h-2.5 w-2.5 rounded-full"
              :style="{ backgroundColor: store.colorMap.get(item.product_code) ?? '#CBD5E1' }"
            />
            <span>{{ item.product_name }}</span>
            <span class="font-num text-xs text-slate-500">{{ item.product_code }}</span>
          </span>
        </el-option>
      </el-select>
      <span class="font-num shrink-0 text-xs" :class="store.selectedCount >= MAX_SELECTED_PRODUCTS ? 'text-red-600' : 'text-slate-500'">
        {{ store.selectedCount }}/{{ MAX_SELECTED_PRODUCTS }}
      </span>
    </div>

    <ul class="flex flex-wrap gap-1.5">
      <li
        v-for="chip in chips"
        :key="chip.code"
        class="flex items-center gap-1.5 rounded-full border border-slate-200 bg-white py-0.5 pl-2 pr-1 text-xs"
      >
        <i class="h-2.5 w-2.5 rounded-full" :style="{ backgroundColor: chip.color }" />
        <span class="max-w-[160px] truncate">{{ chip.name }}</span>
        <button
          type="button"
          class="rounded-full px-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          :aria-label="`移除 ${chip.name}`"
          @keydown="onChipKeydown($event, chip.code)"
          @click="removeChip(chip.code)"
        >
          ×
        </button>
      </li>
      <li v-if="chips.length === 0" class="text-xs text-slate-400">
        未选择产品：搜索并勾选后同时最多显示 {{ MAX_SELECTED_PRODUCTS }} 条曲线
      </li>
    </ul>
  </div>
</template>
