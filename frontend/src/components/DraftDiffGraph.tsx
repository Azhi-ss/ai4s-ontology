import React, { useEffect, useRef } from 'react';
import { getAtlasChartPalette } from '../styles/themeTokens';
import type { OntologyBundle, PatchEntry } from '../types/ontology';
import { echarts, type GraphECharts } from '../utils/echartsGraph';

interface DraftDiffGraphProps {
  mergedBundle: OntologyBundle;
  patchEntries: PatchEntry[];
  excludedCodes: Set<string>;
  testId?: string;
  height?: number;
}

export const DraftDiffGraph: React.FC<DraftDiffGraphProps> = ({
  mergedBundle,
  patchEntries,
  excludedCodes,
  testId = 'diff-graph-canvas',
  height = 300,
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<GraphECharts | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const visibleEntries = patchEntries.filter((e) => !excludedCodes.has(e.code));
    if (visibleEntries.length === 0) {
      if (instanceRef.current) {
        instanceRef.current.clear();
      }
      return;
    }

    const pal = getAtlasChartPalette();
    if (!instanceRef.current) {
      instanceRef.current = echarts.init(host);
    }
    const chart = instanceRef.current;

    const termName = new Map<string, string>();
    const termParent = new Map<string, string | null>();
    for (const e of mergedBundle.entity_types) {
      termName.set(e.code, e.name);
      termParent.set(e.code, e.parent ?? null);
    }
    for (const r of mergedBundle.relation_types) termName.set(r.code, r.name);
    for (const p of mergedBundle.properties) termName.set(p.code, p.name);
    for (const pm of mergedBundle.parameter_catalog) termName.set(pm.code, pm.name);

    const nodeMap = new Map<
      string,
      { code: string; name: string; op?: PatchEntry['op']; kind?: PatchEntry['kind'] }
    >();
    const linkList: Array<{
      source: string;
      target: string;
      label: string;
      color: string;
      dashed: boolean;
    }> = [];
    const seenLinks = new Set<string>();

    const ensureNode = (
      code: string,
      fallbackName?: string,
      op?: PatchEntry['op'],
      kind?: PatchEntry['kind'],
    ) => {
      if (!code || nodeMap.size >= 1500) return;
      const existing = nodeMap.get(code);
      if (existing) {
        if (op && !existing.op) existing.op = op;
        if (kind && !existing.kind) existing.kind = kind;
        return;
      }
      nodeMap.set(code, {
        code,
        name: termName.get(code) || fallbackName || code,
        op,
        kind,
      });
    };

    for (const entry of visibleEntries.slice(0, 1500)) {
      const afterObj = (entry.after || entry.before || {}) as Record<string, unknown>;
      ensureNode(
        entry.code,
        typeof afterObj.name === 'string' ? afterObj.name : entry.code,
        entry.op,
        entry.kind,
      );
      const opColor =
        entry.op === 'add'
          ? pal.diffAdd
          : entry.op === 'modify'
            ? pal.diffModify
            : pal.diffDelete;

      const parentCode =
        typeof afterObj.parent === 'string'
          ? afterObj.parent
          : termParent.get(entry.code);
      if (parentCode && !excludedCodes.has(parentCode)) {
        ensureNode(parentCode);
        const lkey = `${entry.code}->${parentCode}:inherit`;
        if (!seenLinks.has(lkey) && nodeMap.has(parentCode)) {
          seenLinks.add(lkey);
          linkList.push({
            source: entry.code,
            target: parentCode,
            label: '继承',
            color: opColor,
            dashed: true,
          });
        }
      }

      if (entry.kind === 'relation') {
        const sources = Array.isArray(afterObj.source) ? (afterObj.source as string[]) : [];
        const targets = Array.isArray(afterObj.target) ? (afterObj.target as string[]) : [];
        for (const s of sources) {
          if (excludedCodes.has(s)) continue;
          ensureNode(s);
          const lkey = `${s}->${entry.code}:src`;
          if (!seenLinks.has(lkey) && nodeMap.has(s)) {
            seenLinks.add(lkey);
            linkList.push({
              source: s,
              target: entry.code,
              label: '起点',
              color: pal.graphRelation,
              dashed: false,
            });
          }
        }
        for (const t of targets) {
          if (excludedCodes.has(t)) continue;
          ensureNode(t);
          const lkey = `${entry.code}->${t}:tgt`;
          if (!seenLinks.has(lkey) && nodeMap.has(t)) {
            seenLinks.add(lkey);
            linkList.push({
              source: entry.code,
              target: t,
              label: '终点',
              color: pal.graphRelation,
              dashed: false,
            });
          }
        }
      }

      if (entry.kind === 'attribute' || entry.kind === 'parameter') {
        const owners = Array.isArray(afterObj.owners)
          ? (afterObj.owners as string[])
          : Array.isArray(afterObj.applies_to)
            ? (afterObj.applies_to as string[])
            : [];
        for (const owner of owners) {
          if (excludedCodes.has(owner)) continue;
          ensureNode(owner);
          const lkey = `${entry.code}->${owner}:owner`;
          if (!seenLinks.has(lkey) && nodeMap.has(owner)) {
            seenLinks.add(lkey);
            linkList.push({
              source: entry.code,
              target: owner,
              label: '归属',
              color: pal.graphAttribute,
              dashed: true,
            });
          }
        }
      }
    }

    const nodes = Array.from(nodeMap.values()).map((n) => {
      const color =
        n.op === 'add'
          ? pal.diffAdd
          : n.op === 'modify'
            ? pal.diffModify
            : n.op === 'deprecate' || n.op === 'delete'
              ? pal.diffDelete
              : pal.graphEntity;
      const bg =
        n.op === 'add'
          ? pal.diffAddBg
          : n.op === 'modify'
            ? pal.diffModifyBg
            : n.op === 'deprecate' || n.op === 'delete'
              ? pal.diffDeleteBg
              : pal.bgPanel;
      const symbol =
        n.kind === 'relation'
          ? 'diamond'
          : n.kind === 'attribute'
            ? 'roundRect'
            : n.kind === 'parameter'
              ? 'triangle'
              : 'circle';
      return {
        id: n.code,
        name: n.name,
        symbol,
        symbolSize: n.op ? 19 : 14,
        itemStyle: {
          color: bg,
          borderColor: color,
          borderWidth: n.op ? 2.4 : 1.5,
        },
        label: {
          show: true,
          position: 'right' as const,
          formatter: n.name,
          color: pal.textPrimary,
          fontSize: 12,
        },
      };
    });

    chart.setOption(
      {
        backgroundColor: pal.bgCanvas,
        tooltip: {
          trigger: 'item',
          backgroundColor: pal.bgPanel,
          borderColor: pal.line,
          textStyle: { color: pal.textPrimary, fontSize: 12 },
        },
        series: [
          {
            type: 'graph',
            layout: 'force',
            roam: true,
            draggable: true,
            force: { repulsion: 210, edgeLength: [75, 130], gravity: 0.1 },
            data: nodes,
            links: linkList.map((l) => ({
              source: l.source,
              target: l.target,
              lineStyle: {
                color: l.color,
                width: 1.7,
                type: l.dashed ? ('dashed' as const) : ('solid' as const),
              },
              label: {
                show: false,
                formatter: l.label,
                fontSize: 10,
                color: pal.textSecondary,
              },
              emphasis: { label: { show: true } },
            })),
          },
        ],
      },
      true,
    );

    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(host);
    return () => observer.disconnect();
  }, [mergedBundle, patchEntries, excludedCodes]);

  useEffect(() => {
    return () => {
      if (instanceRef.current) {
        instanceRef.current.dispose();
        instanceRef.current = null;
      }
    };
  }, []);

  return (
    <div
      ref={hostRef}
      className="diff-graph-box"
      data-testid={testId}
      style={{ height: `${height}px` }}
    />
  );
};
