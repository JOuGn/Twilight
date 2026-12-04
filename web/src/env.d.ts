/// <reference types="vite/client" />

// 构建期环境变量（.env / .env.local）。缺省即 mock on，便于无后端时先跑通渲染。
interface ImportMetaEnv {
  /** 'false' 走真实 /api，其余值（含未设置）走 mock。 */
  readonly VITE_USE_MOCK?: string;
  /** mock 响应延迟毫秒数，缺省 0（保证测试确定性）。 */
  readonly VITE_MOCK_LATENCY?: string;
}
