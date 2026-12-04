/**
 * 类型契约：与 F:\Code\DataHub\contracts\datahub-fund-v1.openapi.yaml 逐字一致。
 * 冻结契约 v1（components.schemas）。改动本文件必须同步改契约，禁止前端自造字段。
 *
 * 对应关系：
 *   SeriesBundle      <- components.schemas.SeriesBundle（required 15 项，additionalProperties: false）
 *   MonthlyRow        <- SeriesBundle.monthly.items
 *   AnnualMetrics     <- SeriesBundle.annual
 *   ContractRef       <- components.schemas.ContractRef
 *   ResultRef         <- components.schemas.ResultRef（SeriesBundle.result 可为 null）
 *   ProductsResponse / ProductItem <- components.schemas.ProductsResponse
 *   Health            <- components.schemas.Health
 *   ApiError          <- components.schemas.Error
 *
 * 硬约束（契约 description 原文）：dates 严格升序、无重复；
 * dates/unit_nav/cumulative_nav/ret/drawdown 恒等长；缺失值只能是 null，禁止补 0。
 */

/** ContractRef：fund 契约版本（现值 "3"）+ CONTRACT_SHA 前缀（现值 7a4f22e5f9d2…）。 */
export interface ContractRef {
  version: string;
  sha: string;
}

/** ResultRef：本响应所依据的已登记计算结果；未登记结果禁止外发。result_id 形如 res_[0-9a-f]{32}。 */
export interface ResultRef {
  result_id: string;
  source_rev: Record<string, number>;
  formula_version: string;
  engine: string;
  engine_version: string;
}

/** SeriesBundle.status 枚举（契约原值）。 */
export type BundleStatus = 'ok' | 'no_data' | 'insufficient' | 'unknown_product';

/** SeriesBundle.monthly.items：returns 恒 12 项（1..12 月），空月/无前期基准 = null。 */
export interface MonthlyRow {
  year: number;
  returns: (number | null)[];
  annual_total: number | null;
}

/** SeriesBundle.annual：双年化（线性 R×365/d；复合 (1+R)^(365/d)-1；d=实际收益天数）。 */
export interface AnnualMetrics {
  linear: number | null;
  compound: number | null;
}

/** SeriesBundle：GET /api/v1/fund/series/{product_code} 的 200 响应体。 */
export interface SeriesBundle {
  code: string;
  name: string;
  start: string | null;
  end: string | null;
  status: BundleStatus;
  dates: string[];
  /** 仅单位净值展示用，不参与指标推断（口径 U4）。 */
  unit_nav: (number | null)[];
  cumulative_nav: (number | null)[];
  /** 累计/区间收益率（小数）；基日为 null → 前端绘制在 0%。 */
  ret: (number | null)[];
  /** 回撤（小数，≤0，保留负号）。 */
  drawdown: (number | null)[];
  monthly: MonthlyRow[];
  annual: AnnualMetrics;
  contract: ContractRef;
  result: ResultRef | null;
  data_as_of: string;
}

/** ProductsResponse.items 元素。 */
export interface ProductItem {
  product_code: string;
  product_name: string;
  product_type: string | null;
  nav_first_date: string | null;
  latest_nav_date: string | null;
  nav_row_count: number;
}

/** ProductsResponse：GET /api/v1/fund/products 的 200 响应体。 */
export interface ProductsResponse {
  data_as_of: string;
  contract: ContractRef;
  count: number;
  items: ProductItem[];
}

/** Health.status 枚举（契约原值）。 */
export type HealthStatus = 'ok' | 'degraded' | 'down';

/** Health：GET /api/v1/fund/health 的 200 响应体。 */
export interface Health {
  status: HealthStatus;
  db_reachable: boolean;
  data_as_of: string | null;
  nav_row_count: number;
  contract: ContractRef;
  engine: string;
  engine_version: string;
  source: string;
}

/** Error.code 枚举（契约原值）。 */
export type ApiErrorCode =
  | 'INVALID_RANGE'
  | 'TOO_MANY_FUNDS'
  | 'DATA_UNAVAILABLE'
  | 'SNAPSHOT_EXPIRED'
  | 'UPSTREAM_TIMEOUT'
  | 'INTERNAL_ERROR';

/** Error：非 200 业务错误体（message 不含堆栈与凭据）。 */
export interface ApiError {
  code: ApiErrorCode;
  message: string;
  details?: Record<string, unknown>;
}

/** range 查询参数枚举（契约 enum，默认 5y）。 */
export type RangeKey = '5y' | '3y' | '1y' | 'ytd';
