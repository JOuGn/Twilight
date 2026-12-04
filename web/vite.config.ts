import { defineConfig } from 'vitest/config';
import vue from '@vitejs/plugin-vue';

// 规格书 §1/§8：构建产物纯静态，开发期 /api 反代到后端（与 Nginx location /api/ 同构）。
// 不配 '@' 路径别名，模块内一律相对路径导入，避免 Windows 下 URL→path 的平台差异。
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    // 规格书 §9：构建产物 gzip < 700 KB，超阈值先报警不阻断。
    chunkSizeWarningLimit: 700,
  },
  test: {
    // 纯逻辑 + SSR 字符串渲染（vue/server-renderer），不引 jsdom / @vue/test-utils，零新增依赖。
    include: ['tests/**/*.spec.ts'],
    environment: 'node',
  },
});
