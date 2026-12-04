<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useSeriesStore } from '../stores/series';
import {
  CUSTOM_PRESET,
  buildPresets,
  validateWindow,
  windowDays,
  type TimePresetKey,
} from '../utils/timeRange';
import { DAYS_PER_YEAR } from '../utils/format';

/**
 * 时间区间条（S2 冻结口径）：自定义 / YTD / YYYY 起 ×3 / 近三年 / 近一年 / 近六个月。
 *
 * 三条硬要求：
 *   1. 预设按日历年月推算（utils/timeRange），不用 365×n 近似；
 *   2. 起 > 止 → 就地红字提示，不写 store、不发请求；
 *   3. 只做前端切片（数据恒 5y 全量包）→ 任意切换零请求；已自定义后增删产品不重置区间
 *      （窗口真相是 windowFrom/windowTo 日期，store.setSelectedCodes 不动它）。
 */
const store = useSeriesStore();

const presets = computed(() => buildPresets(store.axisEnd ?? new Date().toISOString().slice(0, 10)));
const activeKey = computed<TimePresetKey | ''>(() => store.presetKey);
const isCustom = computed(() => activeKey.value === CUSTOM_PRESET);

/** 自定义输入框的本地态（合法才落 store）。 */
const customFrom = ref('');
const customTo = ref('');
const error = ref<string | null>(null);

watch(
  () => [store.windowFrom, store.windowTo] as const,
  ([from, to]) => {
    if (from) customFrom.value = from;
    if (to) customTo.value = to;
  },
  { immediate: true },
);

const bounds = computed(() => store.windowDateBounds);
const dayCount = computed(() => {
  const b = bounds.value;
  return b === null ? null : windowDays({ from: b[0], to: b[1] });
});

function pick(key: TimePresetKey): void {
  error.value = null;
  store.applyPreset(key); // 零请求
  const b = store.windowDateBounds;
  if (b) {
    customFrom.value = b[0];
    customTo.value = b[1];
  }
}

/** el-date-picker 回值归一（设了 value-format，正常只会给 string）。 */
function coerceDate(value: unknown): string {
  if (typeof value === 'string') return value.slice(0, 10);
  if (value instanceof Date) return value.toISOString().slice(0, 10);
  if (typeof value === 'number') return new Date(value).toISOString().slice(0, 10);
  return '';
}

function onFrom(value: unknown): void {
  customFrom.value = coerceDate(value);
  commitCustom();
}

function onTo(value: unknown): void {
  customTo.value = coerceDate(value);
  commitCustom();
}

/** 就地校验：非法只显红字，store 不动 → 零请求。 */
function commitCustom(): void {
  const message = validateWindow({ from: customFrom.value, to: customTo.value });
  if (message) {
    error.value = message;
    return;
  }
  error.value = null;
  store.setWindowDates(customFrom.value, customTo.value);
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-2">
    <div class="flex flex-wrap items-center gap-1" role="group" aria-label="时间区间预设">
      <button
        v-for="preset in presets"
        :key="preset.key"
        type="button"
        class="rounded-full border px-2.5 py-1 text-xs transition-colors"
        :class="
          activeKey === preset.key
            ? 'border-[#2F5D8A] bg-[#2F5D8A] text-white'
            : 'border-slate-200 bg-white text-[#12263F] hover:bg-slate-50'
        "
        :aria-pressed="activeKey === preset.key"
        @click="pick(preset.key)"
      >
        {{ preset.label }}
      </button>
    </div>

    <div v-if="isCustom" class="flex items-center gap-1.5">
      <el-date-picker
        :model-value="customFrom"
        type="date"
        value-format="YYYY-MM-DD"
        size="small"
        placeholder="起始日"
        class="!w-36"
        @update:model-value="onFrom"
      />
      <span class="text-xs text-slate-400">→</span>
      <el-date-picker
        :model-value="customTo"
        type="date"
        value-format="YYYY-MM-DD"
        size="small"
        placeholder="结束日"
        class="!w-36"
        @update:model-value="onTo"
      />
    </div>

    <span v-if="error" class="text-xs font-medium text-red-600" role="alert">{{ error }}</span>
    <span v-else-if="bounds" class="font-num text-xs text-slate-500">
      {{ bounds[0] }} → {{ bounds[1] }}
      <template v-if="dayCount !== null">
        · {{ dayCount }} 天<template v-if="dayCount < DAYS_PER_YEAR">（年化属外推值）</template>
      </template>
    </span>
    <span v-else class="text-xs text-slate-400">未选择产品，暂无可用区间</span>
  </div>
</template>
