import axios from 'axios';
import type { AxiosError, AxiosInstance, AxiosResponse } from 'axios';
import type { ApiError } from '../types/series';

/**
 * 规格书 §1/§2：axios 单文件封装，baseURL '/api'，统一拦截。
 * 契约硬约束：响应带 ETag，数据未变返回 304 —— 本文件负责 If-None-Match 透传与 304 回吐缓存体，
 * 使「切换产品/时间条/年化切换」零新增请求（§5），网络层只按 URL+params 复用。
 */

/** 会话内 ETag 与响应体缓存（键 = url + 序列化 params）。 */
const etagCache = new Map<string, string>();
const bodyCache = new Map<string, unknown>();

function requestKey(config: { url?: string; params?: unknown }): string {
  const params = config.params === undefined ? '' : JSON.stringify(config.params);
  return `${config.url ?? ''}|${params}`;
}

/** 兼容 AxiosHeaders 与普通对象的头部读取。 */
function readHeader(headers: unknown, name: string): string | undefined {
  if (!headers || typeof headers !== 'object') return undefined;
  const bag = headers as { get?: (n: string) => unknown } & Record<string, unknown>;
  if (typeof bag.get === 'function') {
    const value = bag.get(name);
    return typeof value === 'string' ? value : undefined;
  }
  const direct = bag[name] ?? bag[name.toLowerCase()];
  return typeof direct === 'string' ? direct : undefined;
}

/** 归一化后的请求错误：HTTP 状态 + 契约 Error 体（message 不含堆栈与凭据）。 */
export class HttpError extends Error {
  readonly status: number;
  readonly apiError: ApiError | null;

  constructor(status: number, apiError: ApiError | null, message: string) {
    super(message);
    this.name = 'HttpError';
    this.status = status;
    this.apiError = apiError;
  }
}

export const http: AxiosInstance = axios.create({
  baseURL: '/api',
  timeout: 20_000,
  // 304 交给响应拦截器处理，避免 axios 把它当失败。
  validateStatus: (status: number) => (status >= 200 && status < 300) || status === 304,
});

// 请求拦截：命中本地 ETag 即带 If-None-Match（§3 硬约束）。
http.interceptors.request.use((config) => {
  const etag = etagCache.get(requestKey(config));
  if (etag) config.headers.set('If-None-Match', etag);
  return config;
});

// 响应拦截：200 记录 ETag/响应体；304 回吐缓存体并保留 notModified 标记。
http.interceptors.response.use(
  (response: AxiosResponse) => {
    const key = requestKey(response.config);
    if (response.status === 304) {
      const cached = bodyCache.get(key);
      if (cached !== undefined) response.data = cached;
      return response;
    }
    const etag = readHeader(response.headers, 'etag');
    if (etag) etagCache.set(key, etag);
    bodyCache.set(key, response.data);
    return response;
  },
  (error: AxiosError<ApiError>) => {
    const status = error.response?.status ?? 0;
    const payload = error.response?.data ?? null;
    const apiError: ApiError | null =
      payload && typeof payload === 'object' && typeof payload.code === 'string' ? payload : null;
    return Promise.reject(
      new HttpError(status, apiError, apiError?.message ?? error.message ?? '请求失败'),
    );
  },
);

/** 清空条件请求缓存（测试与强制刷新用）。 */
export function resetConditionalCache(): void {
  etagCache.clear();
  bodyCache.clear();
}
