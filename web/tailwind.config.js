/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,ts,js}'],
  // Element Plus 自带样式，关闭 Tailwind 的 preflight 以免覆盖其基础样式。
  corePlugins: { preflight: false },
  theme: {
    extend: {
      colors: {
        // 图表统一配色锚点（utils/chartTheme.ts 后续复用同一组值）。
        nav: '#2563eb',
        drawdown: '#dc2626',
        grid: '#e5e7eb',
      },
      fontFamily: {
        num: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
};
