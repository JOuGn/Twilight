/** 回撤序列：v / 历史峰值 − 1，空值透传。纯函数，store getter 与测试共用。 */
export function computeDrawdown(nav: (number | null)[]): (number | null)[] {
  let peak = -Infinity;
  return nav.map((v) => {
    if (v == null) return null;
    peak = Math.max(peak, v);
    return peak > 0 ? Number((v / peak - 1).toFixed(6)) : null;
  });
}
