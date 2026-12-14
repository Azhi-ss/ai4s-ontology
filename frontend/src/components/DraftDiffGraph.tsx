import React, { useEffect, useMemo, useRef } from 'react';
import { getAtlasChartPalette } from '../styles/themeTokens';
import type { OntologyBundle, PatchEntry } from '../types/ontology';
import { echarts, type GraphECharts } from '../utils/echartsGraph';

interface DraftDiffGraphProps {
  mergedBundle: OntologyBundle;
  patchEntries: PatchEntry[];
  excludedCodes: Set<string>;
  testId?: string;
  height?: number;
  fillHeight?: boolean;
  expanded?: boolean;
  includeFullHierarchy?: boolean;
  entityDepthByCode?: ReadonlyMap<string, number>;
  highlightDepth?: number | null;
  showAllLabels?: boolean;
  selectedCode?: string | null;
  onSelectNode?: (code: string) => void;
}

interface RawGraphNode {
  code: string;
  name: string;
  op?: PatchEntry['op'];
  kind: PatchEntry['kind'];
}

interface RawGraphLink {
  source: string;
  target: string;
  label: string;
  linkKind: 'inherit' | 'relation' | 'owner';
  op?: PatchEntry['op'];
  dashed: boolean;
}

export const DraftDiffGraph: React.FC<DraftDiffGraphProps> = ({
  mergedBundle,
  patchEntries,
  excludedCodes,
  testId = 'diff-graph-canvas',
  height = 300,
  fillHeight = false,
  expanded = false,
  includeFullHierarchy = false,
  entityDepthByCode,
  highlightDepth = null,
  showAllLabels = false,
  selectedCode = null,
  onSelectNode,
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<GraphECharts | null>(null);
  const onSelectNodeRef = useRef<typeof onSelectNode>(onSelectNode);
  onSelectNodeRef.current = onSelectNode;

  const graphModel = useMemo(() => {
    const visibleEntries = patchEntries.filter((e) => !excludedCodes.has(e.code));
    if (visibleEntries.length === 0 && !includeFullHierarchy) {
      return {
        rawNodes: [] as RawGraphNode[],
        rawLinks: [] as RawGraphLink[],
        termParent: new Map<string, string | null>(),
        matchedDepthCodes: new Set<string>(),
        contextParentCodes: new Set<string>(),
        highlightedCount: 0,
      };
    }

    const patchOpByCode = new Map<string, PatchEntry['op']>();
    for (const entry of visibleEntries) {
      patchOpByCode.set(entry.code, entry.op);
    }

    const termName = new Map<string, string>();
    const termParent = new Map<string, string | null>();
    const termKind = new Map<string, PatchEntry['kind']>();

    const activeEntities = mergedBundle.entity_types.filter(
      (e) => e.lifecycle_status !== 'deprecated',
    );
    const activeRelations = mergedBundle.relation_types.filter(
      (r) => r.lifecycle_status !== 'deprecated',
    );
    const activeProperties = mergedBundle.properties.filter(
      (p) => p.lifecycle_status !== 'deprecated',
    );
    const activeParameters = mergedBundle.parameter_catalog.filter(
      (pm) => pm.lifecycle_status !== 'deprecated',
    );

    for (const e of mergedBundle.entity_types) {
      termName.set(e.code, e.name);
      termParent.set(e.code, e.parent ?? null);
      termKind.set(e.code, 'entity');
    }
    for (const r of mergedBundle.relation_types) {
      termName.set(r.code, r.name);
      termKind.set(r.code, 'relation');
    }
    for (const p of mergedBundle.properties) {
      termName.set(p.code, p.name);
      termKind.set(p.code, 'attribute');
    }
    for (const pm of mergedBundle.parameter_catalog) {
      termName.set(pm.code, pm.name);
      termKind.set(pm.code, 'parameter');
    }

    const nodeMap = new Map<string, RawGraphNode>();
    const rawLinks: RawGraphLink[] = [];
    const seenLinks = new Set<string>();

    const ensureNode = (
      code: string,
      fallbackName?: string,
      op?: PatchEntry['op'],
      kind?: PatchEntry['kind'],
    ) => {
      if (!code || excludedCodes.has(code) || nodeMap.size >= 1500) return;
      const resolvedOp = op ?? patchOpByCode.get(code);
      const existing = nodeMap.get(code);
      if (existing) {
        if (resolvedOp && !existing.op) existing.op = resolvedOp;
        if (kind) existing.kind = kind;
        return;
      }
      nodeMap.set(code, {
        code,
        name: termName.get(code) || fallbackName || code,
        op: resolvedOp,
        kind: kind ?? termKind.get(code) ?? 'entity',
      });
    };

    const addLink = (link: RawGraphLink, keySuffix: string) => {
      if (!nodeMap.has(link.source) || !nodeMap.has(link.target)) return;
      const key = `${link.source}->${link.target}:${keySuffix}`;
      if (seenLinks.has(key)) return;
      seenLinks.add(key);
      rawLinks.push(link);
    };

    if (includeFullHierarchy) {
      for (const ent of activeEntities) {
        if (excludedCodes.has(ent.code)) continue;
        ensureNode(ent.code, ent.name, patchOpByCode.get(ent.code), 'entity');
      }
      for (const ent of activeEntities) {
        if (excludedCodes.has(ent.code) || !ent.parent || excludedCodes.has(ent.parent)) {
          continue;
        }
        ensureNode(ent.parent);
        addLink(
          {
            source: ent.code,
            target: ent.parent,
            label: '继承',
            linkKind: 'inherit',
            op: patchOpByCode.get(ent.code),
            dashed: true,
          },
          'inherit',
        );
      }
      for (const rel of activeRelations) {
        if (excludedCodes.has(rel.code)) continue;
        ensureNode(rel.code, rel.name, patchOpByCode.get(rel.code), 'relation');
        for (const s of rel.source ?? []) {
          if (excludedCodes.has(s)) continue;
          ensureNode(s);
          addLink(
            {
              source: s,
              target: rel.code,
              label: '起点',
              linkKind: 'relation',
              dashed: false,
            },
            'src',
          );
        }
        for (const t of rel.target ?? []) {
          if (excludedCodes.has(t)) continue;
          ensureNode(t);
          addLink(
            {
              source: rel.code,
              target: t,
              label: '终点',
              linkKind: 'relation',
              dashed: false,
            },
            'tgt',
          );
        }
      }
      for (const prop of activeProperties) {
        if (excludedCodes.has(prop.code)) continue;
        ensureNode(prop.code, prop.name, patchOpByCode.get(prop.code), 'attribute');
        for (const owner of prop.owners ?? []) {
          if (excludedCodes.has(owner)) continue;
          ensureNode(owner);
          addLink(
            {
              source: prop.code,
              target: owner,
              label: '归属',
              linkKind: 'owner',
              dashed: true,
            },
            'owner',
          );
        }
      }
      for (const param of activeParameters) {
        if (excludedCodes.has(param.code)) continue;
        ensureNode(param.code, param.name, patchOpByCode.get(param.code), 'parameter');
        for (const owner of param.owners ?? []) {
          if (excludedCodes.has(owner)) continue;
          ensureNode(owner);
          addLink(
            {
              source: param.code,
              target: owner,
              label: '归属',
              linkKind: 'owner',
              dashed: true,
            },
            'owner',
          );
        }
      }
    }

    for (const entry of visibleEntries.slice(0, 1500)) {
      const afterObj = (entry.after || entry.before || {}) as Record<string, unknown>;
      ensureNode(
        entry.code,
        typeof afterObj.name === 'string' ? afterObj.name : entry.code,
        entry.op,
        entry.kind,
      );

      // Walk full parent spine to root so incremental L2..L5 entities remain connected to L1
      let childCode = entry.code;
      let parentCode =
        typeof afterObj.parent === 'string'
          ? afterObj.parent
          : termParent.get(entry.code) ?? null;
      const visitedSpine = new Set<string>([childCode]);
      while (parentCode && !visitedSpine.has(parentCode) && !excludedCodes.has(parentCode)) {
        visitedSpine.add(parentCode);
        ensureNode(parentCode);
        addLink(
          {
            source: childCode,
            target: parentCode,
            label: '继承',
            linkKind: 'inherit',
            op: patchOpByCode.get(childCode),
            dashed: true,
          },
          'inherit',
        );
        childCode = parentCode;
        parentCode = termParent.get(childCode) ?? null;
      }

      if (entry.kind === 'relation') {
        const sources = Array.isArray(afterObj.source) ? (afterObj.source as string[]) : [];
        const targets = Array.isArray(afterObj.target) ? (afterObj.target as string[]) : [];
        for (const s of sources) {
          if (excludedCodes.has(s)) continue;
          ensureNode(s);
          addLink(
            {
              source: s,
              target: entry.code,
              label: '起点',
              linkKind: 'relation',
              dashed: false,
            },
            'src',
          );
        }
        for (const t of targets) {
          if (excludedCodes.has(t)) continue;
          ensureNode(t);
          addLink(
            {
              source: entry.code,
              target: t,
              label: '终点',
              linkKind: 'relation',
              dashed: false,
            },
            'tgt',
          );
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
          addLink(
            {
              source: entry.code,
              target: owner,
              label: '归属',
              linkKind: 'owner',
              dashed: true,
            },
            'owner',
          );
        }
      }
    }

    const rawNodes = Array.from(nodeMap.values());
    const matchedDepthCodes = new Set<string>();
    const contextParentCodes = new Set<string>();

    if (highlightDepth !== null && entityDepthByCode) {
      for (const n of rawNodes) {
        if (n.kind === 'entity' && entityDepthByCode.get(n.code) === highlightDepth) {
          matchedDepthCodes.add(n.code);
          const p = termParent.get(n.code);
          if (p && nodeMap.has(p)) {
            contextParentCodes.add(p);
          }
        }
      }
    }

    return {
      rawNodes,
      rawLinks,
      termParent,
      matchedDepthCodes,
      contextParentCodes,
      highlightedCount:
        highlightDepth !== null && entityDepthByCode
          ? matchedDepthCodes.size
          : rawNodes.length,
    };
  }, [
    mergedBundle,
    patchEntries,
    excludedCodes,
    includeFullHierarchy,
    highlightDepth,
    entityDepthByCode,
  ]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    if (graphModel.rawNodes.length === 0) {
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

    const totalNodes = graphModel.rawNodes.length;
    const { matchedDepthCodes, contextParentCodes } = graphModel;

    const nodes = graphModel.rawNodes.map((n) => {
      const isSelected = selectedCode === n.code;
      const nodeDepth = n.kind === 'entity' ? entityDepthByCode?.get(n.code) ?? null : null;
      const isDepthMatch =
        highlightDepth === null ? true : matchedDepthCodes.has(n.code);
      const isContextParent =
        highlightDepth !== null && !isDepthMatch && contextParentCodes.has(n.code);

      const baseBorder =
        isSelected
          ? pal.accent
          : n.op === 'add'
            ? pal.diffAdd
            : n.op === 'modify'
              ? pal.diffModify
              : n.op === 'deprecate' || n.op === 'delete'
                ? pal.diffDelete
                : pal.graphEntity;
      const baseBg =
        isSelected
          ? pal.bgPanel
          : n.op === 'add'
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

      const baseSize = expanded
        ? n.kind === 'entity'
          ? nodeDepth === 1
            ? 23
            : 18
          : 14
        : n.op
          ? 16
          : 12;

      const symbolSize = isSelected
        ? baseSize + 5
        : highlightDepth !== null && isDepthMatch
          ? baseSize + 4
          : baseSize;

      const opacity =
        highlightDepth === null
          ? 1
          : isDepthMatch || isSelected
            ? 1
            : isContextParent
              ? 0.44
              : 0.14;

      const shouldShowLabel = showAllLabels
        ? highlightDepth === null || isDepthMatch || isContextParent || isSelected
        : highlightDepth !== null
          ? isDepthMatch || isSelected
          : isSelected
            ? true
            : totalNodes > 70 && !expanded
              ? n.kind === 'entity' && (nodeDepth === null || nodeDepth <= 2)
              : totalNodes > 85 && expanded
                ? n.kind === 'entity' || n.kind === 'relation'
                : true;

      const labelPrefix =
        nodeDepth !== null && (expanded || highlightDepth !== null)
          ? `L${nodeDepth} `
          : '';

      return {
        id: n.code,
        code: n.code,
        name: n.name,
        nodeKind: n.kind,
        nodeDepth,
        symbol,
        symbolSize,
        itemStyle: {
          color: baseBg,
          borderColor: baseBorder,
          borderWidth:
            isSelected
              ? 3.2
              : isDepthMatch && highlightDepth !== null
                ? 2.6
                : n.op
                  ? 2.1
                  : 1.4,
          opacity,
        },
        label: {
          show: shouldShowLabel,
          position: 'right' as const,
          formatter: `${labelPrefix}${n.name}`,
          color: pal.textPrimary,
          fontSize: expanded ? 12 : 11,
          fontWeight: isSelected || (highlightDepth !== null && isDepthMatch) ? 600 : 400,
          opacity,
        },
        emphasis: {
          label: { show: true, opacity: 1 },
          itemStyle: { opacity: 1 },
        },
      };
    });

    const initialZoom = expanded
      ? totalNodes > 110
        ? 0.74
        : totalNodes > 55
          ? 0.86
          : 0.96
      : totalNodes > 110
        ? 0.48
        : totalNodes > 55
          ? 0.64
          : 0.88;

    const forceConfig = expanded
      ? {
          repulsion: totalNodes > 90 ? 370 : 310,
          edgeLength: [82, 155],
          gravity: 0.09,
          friction: 0.6,
          layoutAnimation: totalNodes <= 75,
        }
      : {
          repulsion: totalNodes > 90 ? 225 : 195,
          edgeLength: [58, 108],
          gravity: 0.14,
          friction: 0.6,
          layoutAnimation: totalNodes <= 55,
        };

    const resolveLinkColor = (l: RawGraphLink) => {
      if (l.linkKind === 'relation') return pal.graphRelation;
      if (l.linkKind === 'owner') return pal.graphAttribute;
      if (l.op === 'add') return pal.diffAdd;
      if (l.op === 'modify') return pal.diffModify;
      if (l.op === 'deprecate' || l.op === 'delete') return pal.diffDelete;
      return pal.graphEdge;
    };

    chart.setOption(
      {
        animationDuration: totalNodes > 75 ? 0 : 180,
        backgroundColor: pal.bgCanvas,
        tooltip: {
          trigger: 'item',
          backgroundColor: pal.bgPanel,
          borderColor: pal.line,
          textStyle: { color: pal.textPrimary, fontSize: 12 },
          formatter: (params: unknown) => {
            const p = params as {
              dataType?: string;
              data?: {
                code?: string;
                name?: string;
                nodeDepth?: number | null;
                edgeLabel?: string;
              };
            };
            if (p.dataType === 'edge' && p.data?.edgeLabel) {
              return p.data.edgeLabel;
            }
            if (p.data?.code) {
              const lvl = p.data.nodeDepth ? ` [L${p.data.nodeDepth}]` : '';
              return `${p.data.name || p.data.code}${lvl} (${p.data.code})`;
            }
            return '';
          },
        },
        series: [
          {
            type: 'graph',
            layout: 'force',
            roam: true,
            draggable: true,
            zoom: initialZoom,
            edgeSymbol: ['none', 'arrow'],
            edgeSymbolSize: expanded ? [4, 7] : [3, 5],
            labelLayout: showAllLabels ? undefined : { hideOverlap: true },
            force: forceConfig,
            emphasis: { focus: 'adjacency' },
            data: nodes,
            links: graphModel.rawLinks.map((l) => {
              const edgeActive =
                highlightDepth === null ||
                matchedDepthCodes.has(l.source) ||
                matchedDepthCodes.has(l.target);
              return {
                source: l.source,
                target: l.target,
                edgeLabel: `${l.label}：${l.source} -> ${l.target}`,
                lineStyle: {
                  color: resolveLinkColor(l),
                  width: expanded ? 1.6 : 1.35,
                  type: l.dashed ? ('dashed' as const) : ('solid' as const),
                  opacity: highlightDepth === null ? 0.72 : edgeActive ? 0.78 : 0.08,
                },
                label: {
                  show: false,
                  formatter: l.label,
                  fontSize: 10,
                  color: pal.textSecondary,
                },
                emphasis: { label: { show: true } },
              };
            }),
          },
        ],
      },
      true,
    );

    const handleClick = (params: unknown) => {
      const p = params as { dataType?: string; data?: { code?: string; id?: string } };
      const clickedCode = p.data?.code || p.data?.id;
      if (p.dataType === 'node' && clickedCode && onSelectNodeRef.current) {
        onSelectNodeRef.current(clickedCode);
      }
    };
    chart.off('click');
    chart.on('click', handleClick);

    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(host);
    return () => observer.disconnect();
  }, [
    graphModel,
    expanded,
    entityDepthByCode,
    highlightDepth,
    showAllLabels,
    selectedCode,
  ]);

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
      className={`diff-graph-box ${fillHeight ? 'is-fill-height' : ''}`}
      data-testid={testId}
      data-node-count={String(graphModel.rawNodes.length)}
      data-highlight-depth={highlightDepth !== null ? String(highlightDepth) : 'all'}
      data-highlighted-count={String(graphModel.highlightedCount)}
      data-show-all-labels={String(showAllLabels)}
      style={fillHeight ? undefined : { height: `${height}px` }}
    />
  );
};
