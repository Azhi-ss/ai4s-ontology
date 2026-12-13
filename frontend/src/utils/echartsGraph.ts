import * as echarts from 'echarts/core';
import { GraphChart, type GraphSeriesOption } from 'echarts/charts';
import { TooltipComponent, type TooltipComponentOption } from 'echarts/components';
import { LabelLayout } from 'echarts/features';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([GraphChart, TooltipComponent, LabelLayout, CanvasRenderer]);

export type GraphECharts = echarts.ECharts;
export type GraphEChartsOption = echarts.ComposeOption<
  GraphSeriesOption | TooltipComponentOption
>;

export { echarts };
