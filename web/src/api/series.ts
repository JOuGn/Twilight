import { http } from './client';
import { buildBundle, buildHealth, buildProducts } from '../mocks/data';
import type { Health, ProductsResponse, RangeKey, SeriesBundle } from '../types/series';

/**
 * 前端唯一数据入口（规格书 §2，端点取自 datahub-fund-v1.openapi.yaml）。
 * 组件与 store 只允许调用这三个函数，禁止自行拼 URL 或发请求（§5 规则 1）。
 *
 * mock 开关：默认 on。关掉的方式二选一 ——
 *   .env.local 写 VITE_USE_MOCK=false，或构建时 --mode 覆盖；未设置即走 mock。
 * 真实路径下 ETag/304 由 api/client.ts 拦截器负责（If-None-Match 透传）。
 */
export const USE_MOCK: boolean = (import.meta.env.VITE_USE_MOCK ?? 'on') !== 'false';

/** range 默认值照契约（default: "5y"）。 */
export const DEFAULT_RANGE: RangeKey = '5y';

const PRODUCTS_PATH = '/v1/fund/products';
const HEALTH_PATH = '/v1/fund/health';
const seriesPath = (code: string): string => `/v1/fund/series/${encodeURIComponent(code)}`;

function mockLatencyMs(): number {
  const raw = Number(import.meta.env.VITE_MOCK_LATENCY ?? '0');
  return Number.isFinite(raw) && raw > 0 ? raw : 0;
}

function delay<T>(value: T): Promise<T> {
  const ms = mockLatencyMs();
  if (ms === 0) return Promise.resolve(value);
  return new Promise((resolve) => {
    setTimeout(() => resolve(value), ms);
  });
}

/** GET /api/v1/fund/products —— 产品目录（q 模糊匹配 ≥1 字，limit 1..200）。 */
export async function getProducts(q?: string, limit = 50): Promise<ProductsResponse> {
  if (USE_MOCK) return delay(buildProducts(q, limit));
  const trimmed = q?.trim();
  const params: Record<string, string | number> = { limit };
  if (trimmed) params.q = trimmed;
  const { data } = await http.get<ProductsResponse>(PRODUCTS_PATH, { params });
  return data;
}

/**
 * GET /api/v1/fund/series/{product_code} —— 单产品一次拉完整数据包。
 * status 为 insufficient / unknown_product 时数组为空，调用方按状态分支渲染，不抛异常
 * （契约「部分成功语义」）。
 */
export async function getSeriesBundle(code: string, range: RangeKey = DEFAULT_RANGE): Promise<SeriesBundle> {
  if (USE_MOCK) return delay(buildBundle(code, range));
  const { data } = await http.get<SeriesBundle>(seriesPath(code), { params: { range } });
  return data;
}

/** GET /api/v1/fund/health —— 健康与数据截至日。 */
export async function getHealth(): Promise<Health> {
  if (USE_MOCK) return delay(buildHealth());
  const { data } = await http.get<Health>(HEALTH_PATH);
  return data;
}
