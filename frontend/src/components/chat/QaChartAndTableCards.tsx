import React, { useEffect, useRef } from 'react';
import { getScholarlyAtlasChartPalette } from '../../styles/themeTokens';
import type { AgentCitation } from '../../types/ontology';
import {
  echarts,
  type ScientificChartOption,
  type ScientificSeriesOption,
} from '../../utils/echartsGraph';
import { QaCitationPopoverBadge } from './QaMathAndCitation';
import { renderTextWithInlineMath } from './QaProcessFlowAndMermaid';
import type { QaChartFigure, QaMirroredTable } from './qaRichBlocksParser';

export interface QaScientificChartCardProps {
  chart: QaChartFigure;
  citations: AgentCitation[];
  highlightedRef: number | null;
  getDomainDisplayName: (domainId: string) => string;
  onHighlightRef: (refNum: number) => void;
  onOpenLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
}

const LINE_SYMBOLS = ['circle', 'diamond', 'rect', 'triangle'] as const;

export const QaScientificChartCard: React.FC<QaScientificChartCardProps> = ({
  chart,
  citations,
  highlightedRef,
  getDomainDisplayName,
  onHighlightRef,
  onOpenLiterature,
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;

    const palette = getScholarlyAtlasChartPalette();
    const instance = echarts.init(el, undefined, { renderer: 'canvas' });

    const hasRightAxis =
      Boolean(chart.y2Label) || chart.series.some((s) => s.axis === 1);

    const seriesOptions: ScientificSeriesOption[] = chart.series.map((s, idx) => {
      const color =
        palette.seriesColors[idx % palette.seriesColors.length] || palette.accent;
      const fill =
        palette.seriesFills[idx % palette.seriesFills.length] || palette.surface;
      const yAxisIndex = hasRightAxis && s.axis === 1 ? 1 : 0;

      if (s.type === 'bar') {
        return {
          name: s.unit ? `${s.name} (${s.unit})` : s.name,
          type: 'bar',
          yAxisIndex,
          barMaxWidth: 32,
          itemStyle: {
            color: fill,
            borderColor: color,
            borderWidth: 1.4,
            borderRadius: [4, 4, 0, 0],
          },
          data: s.data,
        };
      }

      return {
        name: s.unit ? `${s.name} (${s.unit})` : s.name,
        type: 'line',
        yAxisIndex,
        smooth: 0.2,
        symbol: LINE_SYMBOLS[idx % LINE_SYMBOLS.length],
        symbolSize: 7,
        lineStyle: {
          width: 2.3,
          color,
        },
        itemStyle: {
          color,
          borderColor: palette.surface,
          borderWidth: 1.5,
        },
        data: s.data,
      };
    });

    const legendData = seriesOptions.map((s) => String(s.name ?? '')).filter(Boolean);

    const yAxes: NonNullable<ScientificChartOption['yAxis']> = [
      {
        type: 'value',
        name: chart.yLabel,
        scale: true,
        nameTextStyle: {
          color: palette.accent,
          fontSize: 11.5,
          fontWeight: 600,
          align: 'left',
          fontFamily: palette.fontSans,
        },
        axisLabel: {
          color: palette.secondary,
          fontSize: 11,
          fontFamily: palette.fontNum,
        },
        splitLine: {
          lineStyle: {
            color: palette.subtleLine,
            type: 'dashed',
          },
        },
      },
    ];

    if (hasRightAxis) {
      yAxes.push({
        type: 'value',
        name: chart.y2Label,
        scale: true,
        nameTextStyle: {
          color: palette.copperInk,
          fontSize: 11.5,
          fontWeight: 600,
          align: 'right',
          fontFamily: palette.fontSans,
        },
        axisLabel: {
          color: palette.copperInk,
          fontSize: 11,
          fontFamily: palette.fontNum,
        },
        splitLine: {
          show: false,
        },
      });
    }

    instance.setOption({
      animation: false,
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        backgroundColor: palette.surface,
        borderColor: palette.divider,
        borderWidth: 1,
        textStyle: {
          color: palette.ink,
          fontSize: 12,
          fontFamily: palette.fontSans,
        },
      },
      legend: {
        top: 2,
        left: 'center',
        data: legendData,
        itemWidth: 14,
        itemHeight: 8,
        textStyle: {
          color: palette.secondary,
          fontSize: 11.5,
          fontFamily: palette.fontSans,
        },
      },
      grid: {
        top: legendData.length >= 3 ? 68 : 54,
        left: 58,
        right: hasRightAxis ? 58 : 26,
        bottom: chart.xAxis.some((x) => x.length >= 8) ? 54 : 38,
        containLabel: false,
      },
      xAxis: {
        type: 'category',
        data: chart.xAxis,
        axisLine: { lineStyle: { color: palette.axisLine } },
        axisTick: { alignWithLabel: true, lineStyle: { color: palette.axisLine } },
        axisLabel: {
          color: palette.ink,
          fontSize: 11,
          lineHeight: 15,
          interval: 0,
          rotate: chart.xAxis.length >= 6 ? 18 : 0,
          fontFamily: palette.fontSans,
        },
      },
      yAxis: yAxes,
      series: seriesOptions,
    });

    const ro = new ResizeObserver(() => {
      instance.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      instance.dispose();
    };
  }, [chart]);

  return (
    <article
      id={`qa-canvas-figure-${chart.id}`}
      className="qa-canvas-card qa-chart-card"
      data-testid="qa-scientific-chart-card"
    >
      <header className="qa-canvas-card-header">
        <div className="qa-canvas-title-block">
          <span className="qa-figure-eyebrow">
            FIG. {String(chart.figureNumber).padStart(2, '0')} · QUANTITATIVE COMPARISON
          </span>
          <h4 className="qa-canvas-card-title">{chart.title}</h4>
          {chart.subtitle && <p className="qa-canvas-card-subtitle">{chart.subtitle}</p>}
        </div>

        {chart.citeRefs.length > 0 && (
          <div className="qa-chart-cites">
            {chart.citeRefs.map((refNo) => (
              <QaCitationPopoverBadge
                key={refNo}
                refNum={refNo}
                citations={citations}
                isHighlighted={highlightedRef === refNo}
                getDomainDisplayName={getDomainDisplayName}
                onHighlightRef={onHighlightRef}
                onOpenLiterature={onOpenLiterature}
              />
            ))}
          </div>
        )}
      </header>

      <div
        ref={hostRef}
        className="qa-echarts-host"
        data-testid="qa-echarts-canvas"
        aria-label={chart.title}
      />
    </article>
  );
};

export interface QaMirroredTableCardProps {
  table: QaMirroredTable;
  citations: AgentCitation[];
  highlightedRef: number | null;
  getDomainDisplayName: (domainId: string) => string;
  onHighlightRef: (refNum: number) => void;
  onOpenLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
}

const CELL_CITE_SPLIT_RE = /(\[\d{1,2}\])/g;

function renderCellContent(
  rawCell: string,
  keyPrefix: string,
  props: Omit<QaMirroredTableCardProps, 'table'>,
): React.ReactNode[] {
  const cleaned = rawCell.replace(/\*\*([^*]+)\*\*/g, '$1');
  const parts = cleaned.split(CELL_CITE_SPLIT_RE);
  const nodes: React.ReactNode[] = [];
  parts.forEach((part, idx) => {
    const m = part.match(/^\[(\d{1,2})\]$/);
    if (m) {
      const refNum = Number(m[1]);
      nodes.push(
        <QaCitationPopoverBadge
          key={`${keyPrefix}-c-${idx}`}
          refNum={refNum}
          citations={props.citations}
          isHighlighted={props.highlightedRef === refNum}
          getDomainDisplayName={props.getDomainDisplayName}
          onHighlightRef={props.onHighlightRef}
          onOpenLiterature={props.onOpenLiterature}
        />,
      );
    } else if (part) {
      nodes.push(...renderTextWithInlineMath(part, `${keyPrefix}-t-${idx}`));
    }
  });
  return nodes;
}

export const QaMirroredTableCard: React.FC<QaMirroredTableCardProps> = (props) => {
  const { table } = props;
  return (
    <article
      className="qa-canvas-card qa-mirrored-table-card"
      data-testid="qa-canvas-mirrored-table"
    >
      <header className="qa-canvas-card-header">
        <div className="qa-canvas-title-block">
          <span className="qa-figure-eyebrow">QUANTITATIVE DATA MATRIX</span>
          <h4 className="qa-canvas-card-title">{table.title}</h4>
        </div>
        <span className="qa-canvas-hint-pill">大屏对比视图</span>
      </header>

      <div className="qa-canvas-table-wrap">
        <table className="qa-atlas-table">
          <thead>
            <tr>
              {table.headers.map((h, hi) => (
                <th key={hi}>
                  {renderCellContent(h, `${table.id}-h-${hi}`, props)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, ri) => (
              <tr key={ri}>
                {table.headers.map((_, ci) => (
                  <td key={ci}>
                    {renderCellContent(row[ci] ?? '', `${table.id}-r-${ri}-${ci}`, props)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
};
