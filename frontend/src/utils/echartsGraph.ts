import * as echarts from 'echarts/core';
import {
  BarChart,
  GraphChart,
  LineChart,
  type BarSeriesOption,
  type GraphSeriesOption,
  type LineSeriesOption,
} from 'echarts/charts';
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
  type GridComponentOption,
  type LegendComponentOption,
  type TooltipComponentOption,
} from 'echarts/components';
import { LabelLayout } from 'echarts/features';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([
  GraphChart,
  LineChart,
  BarChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  LabelLayout,
  CanvasRenderer,
]);

export type GraphECharts = echarts.ECharts;
export type GraphEChartsOption = echarts.ComposeOption<
  GraphSeriesOption | TooltipComponentOption
>;
export type ScientificChartOption = echarts.ComposeOption<
  | LineSeriesOption
  | BarSeriesOption
  | GridComponentOption
  | LegendComponentOption
  | TooltipComponentOption
>;
export type ScientificSeriesOption = LineSeriesOption | BarSeriesOption;

export { echarts };
