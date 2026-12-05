import type { EChartsOption } from 'echarts';
import { buildBaseOption, PALETTE } from '@esc-infra/portal-kit';

/** 应用级扩展：在 portal-kit 基线之上叠加本应用的系列/坐标轴约定。 */
export function withBase(option: EChartsOption): EChartsOption {
  const base = buildBaseOption();
  return {
    ...base,
    ...option,
    color: option.color ?? [...PALETTE],
    grid: option.grid ?? base.grid,
    tooltip: option.tooltip ?? base.tooltip,
    axisPointer: option.axisPointer ?? base.axisPointer,
    dataZoom: option.dataZoom ?? base.dataZoom,
  };
}
