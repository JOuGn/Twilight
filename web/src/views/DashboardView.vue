<script setup lang="ts">
import { computed, onMounted } from 'vue';
import DrawdownChart from '../components/DrawdownChart.vue';
import MonthlyTable from '../components/MonthlyTable.vue';
import NavChart from '../components/NavChart.vue';
import ProductPicker from '../components/ProductPicker.vue';
import TimeRangeBar from '../components/TimeRangeBar.vue';
import { USE_MOCK } from '../api/series';
import { DEFAULT_CODE } from '../mocks/data';
import { useSeriesStore, type WindowMetrics } from '../stores/series';
import { MAX_SELECTED_PRODUCTS } from '../utils/chartTheme';
import { DASH, annualModeLabel, fmtNav, fmtPctSigned, fmtDate, pctColorClass } from '../utils/format';

/**
 * 看板主页（规格书 §7）：控制条 → 指标卡 → 双图联动 → 月度表 → 页脚。
 * 数据与窗口全部取自 store（§5 唯一数据源），本页不发任何额外请求；
 * 缩放/切换区间/切换年化 = 纯前端切片。
 */
const store = useSeriesStore();

const bundles = computed(() => store.selectedBundles);
const metrics = computed<Record<string, WindowMetrics>>(() => store.windowMetrics);
const colors = computed(() => store.colorMap);
const annualMode = computed(() => store.annualMode);
const windowDateBounds = computed(() => store.windowDateBounds);

/** 卡片顺序 = code 升序（与配色、图例一致）。 */
const cards = computed(() => bundles.value.map((b) => metrics.value[b.code]).filter((m): m is WindowMetrics => m !== undefined));

const colorBag = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {};
  colors.value.forEach((color, code) => {
    out[code] = color;
  });
  return out;
});

const windowDays = computed(() => cards.value.find((c) => c.windowDays !== null)?.windowDays ?? null);

const footer = computed(() => {
  const first = bundles.value[0];
  return {
    dataAsOf: store.health?.data_as_of ?? first?.data_as_of ?? DASH,
    contract: first ? `v${first.contract.version} · ${first.contract.sha.slice(0, 7)}` : DASH,
    engine: store.health ? `${store.health.engine} ${store.health.engine_version}` : (first?.result?.engine ?? DASH),
    source: store.health?.source ?? (first ? `result ${first.result?.result_id.slice(0, 12) ?? DASH}` : DASH),
    resultId: first?.result?.result_id ?? null,
    status: store.health?.status ?? DASH,
  };
});

function onAnnualMode(mode: 'linear' | 'compound'): void {
  store.setAnnualMode(mode); // 只切 annual 字段展示，零请求
}

/** 最新单位净值（契约仅用于展示，口径 U4）：取窗口内最后一个有效点。 */
function lastNav(code: string): number | null {
  const bundle = store.bundles.get(code);
  if (!bundle) return null;
  for (let i = bundle.unit_nav.length - 1; i >= 0; i -= 1) {
    const v = bundle.unit_nav[i];
    if (v !== null && v !== undefined) return v;
  }
  return null;
}

onMounted(async () => {
  await store.loadProducts();
  await store.loadHealth();
  if (store.selectedCodes.length === 0) {
    const first = store.products?.items.find((i) => i.product_code === DEFAULT_CODE)
      ?? store.products?.items[0];
    if (first) await store.setSelectedCodes([first.product_code]);
  }
});
</script>

<template>
  <div class="grid grid-cols-12 gap-3">
    <!-- 控制条 -->
    <section class="col-span-12 rounded-lg border border-slate-200 bg-white px-3 py-2">
      <div class="flex flex-wrap items-start gap-3">
        <ProductPicker />
        <TimeRangeBar />
      </div>
      <div class="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-slate-500">
        <span>{{ USE_MOCK ? 'mock 数据（零网络请求）' : 'live /api/v1/fund' }}</span>
        <span>已缓存 {{ store.cacheSize }}/{{ 20 }} 只（LRU）</span>
        <span>同屏上限 {{ MAX_SELECTED_PRODUCTS }} 只</span>
        <span v-if="store.error" class="text-red-600">{{ store.error }}</span>
      </div>
    </section>

    <!-- 指标卡：每产品一张，数值全部取自 bundle（不重算） -->
    <section class="col-span-12">
      <header class="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-sm font-semibold text-[#12263F]">
          产品指标
          <span class="ml-2 font-num text-xs font-normal text-slate-500">
            窗口 {{ windowDateBounds ? `${windowDateBounds[0]} → ${windowDateBounds[1]}` : DASH }}
          </span>
        </h2>
        <div class="flex items-center gap-1 text-xs" role="group" aria-label="年化口径">
          <button
            v-for="mode in (['linear', 'compound'] as const)"
            :key="mode"
            type="button"
            class="rounded border px-2 py-0.5"
            :class="annualMode === mode ? 'border-[#2F5D8A] bg-[#2F5D8A] text-white' : 'border-slate-200 bg-white text-slate-600'"
            :aria-pressed="annualMode === mode"
            @click="onAnnualMode(mode)"
          >
            {{ annualModeLabel(mode) }}
          </button>
        </div>
      </header>

      <p v-if="cards.length === 0" class="rounded-lg border border-dashed border-slate-200 bg-white px-3 py-6 text-center text-xs text-slate-400">
        请选择产品（可多选，最多 {{ MAX_SELECTED_PRODUCTS }} 只）
      </p>

      <div v-else class="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <article
          v-for="card in cards"
          :key="card.code"
          class="rounded-lg border border-slate-200 bg-white p-3"
        >
          <header class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <h3 class="truncate text-sm font-semibold text-[#12263F]">{{ card.name }}</h3>
              <p class="font-num text-xs text-slate-500">
                {{ card.code }} · {{ card.productType ?? DASH }}
              </p>
            </div>
            <span
              class="shrink-0 rounded px-1.5 py-0.5 text-[11px]"
              :class="card.status === 'ok' ? 'bg-slate-100 text-slate-600' : 'bg-amber-50 text-amber-700'"
            >
              {{ card.status }}
            </span>
          </header>

          <dl class="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
            <div class="col-span-2 flex items-center justify-between gap-2">
              <dt class="text-slate-500">实际区间</dt>
              <dd class="font-num">{{ fmtDate(card.actualFrom) }} → {{ fmtDate(card.actualTo) }}</dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500">点数</dt>
              <dd class="font-num">{{ card.pointCount }}<span class="text-slate-400">（缺 {{ card.nullCount }}）</span></dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500">区间收益</dt>
              <dd class="font-num" :class="pctColorClass(card.rangeReturn)">{{ fmtPctSigned(card.rangeReturn) }}</dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500" title="直取 bundle.annual（引擎全区间口径，d=实际收益天数），前端不按窗口重算">
                年化（{{ annualModeLabel(annualMode) }}）
              </dt>
              <dd class="font-num" :class="pctColorClass(annualMode === 'linear' ? card.annualLinear : card.annualCompound)">
                {{ fmtPctSigned(annualMode === 'linear' ? card.annualLinear : card.annualCompound) }}
                <span v-if="card.extrapolated" class="ml-1 rounded bg-amber-50 px-1 text-amber-700">外推值</span>
              </dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500">最大回撤</dt>
              <dd class="font-num text-[#7A4E57]">{{ fmtPctSigned(card.maxDrawdown) }}</dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500">当前回撤</dt>
              <dd class="font-num text-[#7A4E57]">{{ fmtPctSigned(card.currentDrawdown) }}</dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500" title="契约 v3 SeriesBundle 未提供波动率字段">波动率</dt>
              <dd class="font-num text-slate-400" title="契约未提供，前端不重算">{{ DASH }}</dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500" title="契约 v3 SeriesBundle 未提供夏普比率字段">夏普</dt>
              <dd class="font-num text-slate-400" title="契约未提供，前端不重算">{{ DASH }}</dd>
            </div>
            <div class="flex items-center justify-between gap-2">
              <dt class="text-slate-500" title="unit_nav，契约口径 U4：仅展示">最新单位净值</dt>
              <dd class="font-num">{{ fmtNav(lastNav(card.code)) }}</dd>
            </div>
          </dl>
        </article>
      </div>
      <p class="mt-1 text-[11px] text-slate-400">
        波动率与夏普在冻结契约 v3 的 SeriesBundle 中无对应字段，前端按「不重算」口径固定显示 {{ DASH }}（待你定：扩契约或授权前端按 ret 估计）。
      </p>
    </section>

    <!-- 双图联动（同一 CHART_GROUP，页面唯一可见滑块在净值图底部） -->
    <section class="col-span-12 space-y-3">
      <NavChart />
      <DrawdownChart />
    </section>

    <!-- 月度表 -->
    <section class="col-span-12">
      <MonthlyTable
        :bundles="bundles"
        :colors="colorBag"
        :annual-mode="annualMode"
        :window-days="windowDays"
        @update:annual-mode="onAnnualMode"
      />
    </section>

    <!-- 页脚 -->
    <footer class="col-span-12 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-500">
      <span>数据截至 <b class="font-num text-[#12263F]">{{ footer.dataAsOf }}</b></span>
      <span>契约 <b class="font-num text-[#12263F]">{{ footer.contract }}</b></span>
      <span>引擎 <b class="font-num text-[#12263F]">{{ footer.engine }}</b></span>
      <span>来源 <b class="font-num text-[#12263F]">{{ footer.source }}</b></span>
      <span>健康 <b class="font-num text-[#12263F]">{{ footer.status }}</b></span>
      <span v-if="footer.resultId" class="font-num">result {{ footer.resultId.slice(0, 12) }}…</span>
    </footer>
  </div>
</template>
