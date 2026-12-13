import type { getAtlasChartPalette } from '../styles/themeTokens';
import type {
  EntityType,
  OntologyBundle,
  PatchEntry,
  TermKind,
  UnifiedTermItem,
} from '../types/ontology';

export type AtlasPalette = ReturnType<typeof getAtlasChartPalette>;
export type AtlasViewMode = 'full' | 'focus';

export interface BuildAtlasGraphParams {
  bundle: OntologyBundle | null;
  termByCode: Map<string, UnifiedTermItem>;
  filteredEntities: Array<UnifiedTermItem & { kind: 'entity' }>;
  activeTerm: UnifiedTermItem | null;
  focusMode: boolean;
  expandProperties: boolean;
  showDeprecated: boolean;
  showAllLabels: boolean;
  diffEntries: PatchEntry[];
  diffOpByCode: Map<string, PatchEntry['op']>;
  palette: AtlasPalette;
}

export interface AtlasGraphNode {
  id: string;
  code: string;
  name: string;
  kind: TermKind;
  module: string;
  x?: number;
  y?: number;
  symbol?: 'circle' | 'roundRect' | 'diamond';
  symbolSize: number;
  itemStyle: {
    color: string;
    borderColor: string;
    borderWidth: number;
    borderType: 'solid' | 'dashed';
    opacity?: number;
  };
  label: {
    show: boolean;
    position: 'right';
    color: string;
    fontFamily: string;
    fontWeight: number;
    fontSize: number;
    formatter: () => string;
  };
  emphasis: {
    label: {
      show: true;
    };
  };
}

export interface AtlasGraphLink {
  source: string;
  target: string;
  relationLabel: string;
  lineStyle: {
    color: string;
    width: number;
    type: 'solid' | 'dashed';
    curveness: number;
    opacity?: number;
  };
  label: {
    show: boolean;
    formatter: string;
    fontSize: number;
    color: string;
  };
  emphasis: {
    label: {
      show: true;
    };
  };
}

export interface AtlasGraphResult {
  mode: AtlasViewMode;
  nodes: AtlasGraphNode[];
  links: AtlasGraphLink[];
  focusCode: string | null;
  focusTermName: string;
  entityNodeCount: number;
  propertyNodeCount: number;
  totalEntityPoolCount: number;
  summaryText: string;
}

interface RawGraphEdge {
  key: string;
  source: string;
  target: string;
  label: string;
  kind: 'inherit' | 'rel' | 'prop';
  relCode: string | null;
}

export function buildAtlasGraph({
  bundle,
  termByCode,
  filteredEntities,
  activeTerm,
  focusMode,
  expandProperties,
  showDeprecated,
  showAllLabels,
  diffEntries,
  diffOpByCode,
  palette: pal,
}: BuildAtlasGraphParams): AtlasGraphResult {
  if (!bundle) {
    return {
      mode: focusMode ? 'focus' : 'full',
      nodes: [],
      links: [],
      focusCode: null,
      focusTermName: '',
      entityNodeCount: 0,
      propertyNodeCount: 0,
      totalEntityPoolCount: 0,
      summaryText: '关系图 · 0 / 0 实体（0 连线）',
    };
  }

  const totalEntityPoolCount = bundle.entity_types.filter((e) =>
    showDeprecated ? true : e.lifecycle_status !== 'deprecated',
  ).length;

  const focusCandidate =
    activeTerm?.code ?? bundle.root_code ?? bundle.entity_types[0]?.code ?? null;
  const focusTerm = focusCandidate ? termByCode.get(focusCandidate) ?? null : null;
  const focusTermName = focusTerm?.name ?? focusCandidate ?? '';

  const pickedCodes = new Set<string>();
  const edges: RawGraphEdge[] = [];
  const edgeKeys = new Set<string>();

  const isTermAllowed = (code: string): boolean => {
    const term = termByCode.get(code);
    if (!term) return false;
    if (!showDeprecated && term.lifecycle_status === 'deprecated' && code !== focusCandidate) {
      return false;
    }
    return true;
  };

  const addCode = (code: string | null | undefined): boolean => {
    if (!code || !isTermAllowed(code)) return false;
    pickedCodes.add(code);
    return true;
  };

  const addEdge = (
    source: string,
    target: string,
    label: string,
    kind: 'inherit' | 'rel' | 'prop',
    relCode: string | null = null,
    dedupeId?: string,
  ) => {
    if (!pickedCodes.has(source) || !pickedCodes.has(target)) return;
    const key = dedupeId ?? `${source}->${target}:${kind}:${relCode ?? label}`;
    if (edgeKeys.has(key)) return;
    edgeKeys.add(key);
    edges.push({ key, source, target, label, kind, relCode });
  };

  if (focusMode) {
    // Focused 1-hop ego neighborhood around `focusCandidate`
    if (focusCandidate) {
      addCode(focusCandidate);
      for (const entry of diffEntries) {
        addCode(entry.code);
      }

      if (focusTerm?.kind === 'entity') {
        let cur: EntityType | undefined = focusTerm;
        for (let hop = 0; hop < 3 && cur?.parent; hop++) {
          if (addCode(cur.parent)) {
            addEdge(cur.code, cur.parent, '继承', 'inherit', null, `${cur.code}->${cur.parent}:inherit`);
          }
          const next = termByCode.get(cur.parent);
          cur = next?.kind === 'entity' ? next : undefined;
        }

        for (const ent of bundle.entity_types) {
          if (ent.parent === focusCandidate && addCode(ent.code)) {
            addEdge(ent.code, focusCandidate, '继承', 'inherit', null, `${ent.code}->${focusCandidate}:inherit`);
          }
        }

        for (const rel of bundle.relation_types) {
          if (!showDeprecated && rel.lifecycle_status === 'deprecated') continue;
          if (rel.source.includes(focusCandidate)) {
            for (const tgt of rel.target) {
              if (addCode(tgt)) {
                addEdge(focusCandidate, tgt, rel.name, 'rel', rel.code, `${focusCandidate}->${tgt}:rel:${rel.code}`);
              }
            }
          }
          if (rel.target.includes(focusCandidate)) {
            for (const src of rel.source) {
              if (addCode(src)) {
                addEdge(src, focusCandidate, rel.name, 'rel', rel.code, `${src}->${focusCandidate}:rel:${rel.code}`);
              }
            }
          }
        }

        for (const prop of bundle.properties) {
          if (prop.owners.includes(focusCandidate) && addCode(prop.code)) {
            addEdge(focusCandidate, prop.code, '属性', 'prop', prop.code, `${focusCandidate}->${prop.code}:prop`);
          }
        }
        for (const param of bundle.parameter_catalog) {
          if (param.owners.includes(focusCandidate) && addCode(param.code)) {
            addEdge(focusCandidate, param.code, '指标', 'prop', param.code, `${focusCandidate}->${param.code}:param`);
          }
        }
      } else if (focusTerm?.kind === 'relation') {
        for (const src of focusTerm.source) {
          if (addCode(src)) {
            addEdge(src, focusTerm.code, '起点', 'rel', focusTerm.code, `${src}->${focusTerm.code}:src`);
          }
        }
        for (const tgt of focusTerm.target) {
          if (addCode(tgt)) {
            addEdge(focusTerm.code, tgt, '终点', 'rel', focusTerm.code, `${focusTerm.code}->${tgt}:tgt`);
          }
        }
      } else if (focusTerm?.kind === 'attribute' || focusTerm?.kind === 'parameter') {
        for (const owner of focusTerm.owners) {
          if (addCode(owner)) {
            addEdge(
              owner,
              focusTerm.code,
              focusTerm.kind === 'parameter' ? '指标' : '属性',
              'prop',
              focusTerm.code,
              `${owner}->${focusTerm.code}:owner`,
            );
          }
        }
      }
    }
  } else {
    // Default Full-Graph Overview: ALL filtered entity nodes + inheritance/relation edges
    const visibleEntityCodes = new Set<string>();
    for (const ent of filteredEntities) {
      if (addCode(ent.code)) {
        visibleEntityCodes.add(ent.code);
      }
    }
    // Preserve diff entity visibility during diff preview
    for (const entry of diffEntries) {
      const dTerm = termByCode.get(entry.code);
      if (dTerm?.kind === 'entity' && addCode(entry.code)) {
        visibleEntityCodes.add(entry.code);
      }
    }

    // 1. Inheritance edges between visible entities
    for (const code of visibleEntityCodes) {
      const term = termByCode.get(code);
      if (term?.kind === 'entity' && term.parent && term.parent !== code && visibleEntityCodes.has(term.parent)) {
        addEdge(code, term.parent, '继承', 'inherit', null, `${code}->${term.parent}:inherit`);
      }
    }

    // 2. Relation edges between visible entities
    for (const rel of bundle.relation_types) {
      if (!showDeprecated && rel.lifecycle_status === 'deprecated') continue;
      for (const s of rel.source) {
        if (!visibleEntityCodes.has(s)) continue;
        for (const t of rel.target) {
          if (!visibleEntityCodes.has(t)) continue;
          addEdge(s, t, rel.name, 'rel', rel.code, `${s}->${t}:rel:${rel.code}`);
        }
      }
    }

    // 3. Optional expanded data-property purple nodes + ownership edges
    if (expandProperties) {
      for (const prop of bundle.properties) {
        if (!showDeprecated && prop.lifecycle_status === 'deprecated') continue;
        const visibleOwners = prop.owners.filter((o) => visibleEntityCodes.has(o));
        if (visibleOwners.length === 0) continue;
        if (addCode(prop.code)) {
          for (const owner of visibleOwners) {
            addEdge(owner, prop.code, '属性', 'prop', prop.code, `${owner}->${prop.code}:prop`);
          }
        }
      }
    }
  }

  // Compute node degrees & selection highlight sets
  const degreeByCode = new Map<string, number>();
  for (const code of pickedCodes) degreeByCode.set(code, 0);
  for (const e of edges) {
    degreeByCode.set(e.source, (degreeByCode.get(e.source) ?? 0) + 1);
    degreeByCode.set(e.target, (degreeByCode.get(e.target) ?? 0) + 1);
  }

  const primarySelectedCodes = new Set<string>();
  const highlightedNodeCodes = new Set<string>();
  const highlightedEdgeKeys = new Set<string>();

  if (focusMode) {
    if (focusCandidate && pickedCodes.has(focusCandidate)) {
      primarySelectedCodes.add(focusCandidate);
      highlightedNodeCodes.add(focusCandidate);
    }
    for (const e of edges) {
      if (e.source === focusCandidate || e.target === focusCandidate) {
        highlightedNodeCodes.add(e.source);
        highlightedNodeCodes.add(e.target);
        highlightedEdgeKeys.add(e.key);
      }
    }
  } else if (activeTerm) {
    if (activeTerm.kind === 'entity' && pickedCodes.has(activeTerm.code)) {
      primarySelectedCodes.add(activeTerm.code);
      highlightedNodeCodes.add(activeTerm.code);
      for (const e of edges) {
        if (e.source === activeTerm.code || e.target === activeTerm.code) {
          highlightedNodeCodes.add(e.source);
          highlightedNodeCodes.add(e.target);
          highlightedEdgeKeys.add(e.key);
        }
      }
    } else if (activeTerm.kind === 'relation') {
      for (const e of edges) {
        if (e.relCode === activeTerm.code) {
          highlightedEdgeKeys.add(e.key);
          highlightedNodeCodes.add(e.source);
          highlightedNodeCodes.add(e.target);
          primarySelectedCodes.add(e.source);
          primarySelectedCodes.add(e.target);
        }
      }
      for (const code of [...activeTerm.source, ...activeTerm.target]) {
        if (pickedCodes.has(code)) {
          highlightedNodeCodes.add(code);
          primarySelectedCodes.add(code);
        }
      }
    } else if (activeTerm.kind === 'attribute' || activeTerm.kind === 'parameter') {
      if (pickedCodes.has(activeTerm.code)) {
        primarySelectedCodes.add(activeTerm.code);
        highlightedNodeCodes.add(activeTerm.code);
      }
      for (const owner of activeTerm.owners) {
        if (pickedCodes.has(owner)) {
          highlightedNodeCodes.add(owner);
          if (!pickedCodes.has(activeTerm.code)) {
            primarySelectedCodes.add(owner);
          }
        }
      }
      for (const e of edges) {
        if (e.relCode === activeTerm.code || e.target === activeTerm.code) {
          highlightedEdgeKeys.add(e.key);
        }
      }
    }
  }

  // Landmark entities for large full-graph readability when `showAllLabels` is off
  const isDenseFullGraph = !focusMode && pickedCodes.size > 45;
  const landmarkCodes = new Set<string>();
  if (isDenseFullGraph) {
    const entityCandidates = Array.from(pickedCodes)
      .map((c) => termByCode.get(c))
      .filter((t): t is UnifiedTermItem & { kind: 'entity' } => Boolean(t && t.kind === 'entity'));
    // Include root entities with children/edges + top hubs up to 12 landmarks
    const sortedByDegree = [...entityCandidates].sort(
      (a, b) => (degreeByCode.get(b.code) ?? 0) - (degreeByCode.get(a.code) ?? 0),
    );
    for (const ent of sortedByDegree) {
      if (!ent.parent && (degreeByCode.get(ent.code) ?? 0) >= 2) {
        landmarkCodes.add(ent.code);
      }
      if (landmarkCodes.size >= 8) break;
    }
    for (const ent of sortedByDegree) {
      if (landmarkCodes.size >= 12) break;
      if ((degreeByCode.get(ent.code) ?? 0) >= 6) {
        landmarkCodes.add(ent.code);
      }
    }
  }

  let entityNodeCount = 0;
  let propertyNodeCount = 0;

  // Deterministic module-sector initial coordinates for Full-Graph force solver
  // so same-module entities cluster naturally with minimal edge crossings.
  const orderedCodes = Array.from(pickedCodes);
  const initialPosByCode = new Map<string, { x: number; y: number }>();
  if (!focusMode && orderedCodes.length > 1) {
    const sortedForSeed = [...orderedCodes].sort((a, b) => {
      const ta = termByCode.get(a);
      const tb = termByCode.get(b);
      const ma = ta?.module ?? '';
      const mb = tb?.module ?? '';
      if (ma !== mb) return ma.localeCompare(mb, 'zh-CN');
      if (ta?.kind !== tb?.kind) return (ta?.kind ?? '').localeCompare(tb?.kind ?? '');
      return a.localeCompare(b);
    });
    const total = sortedForSeed.length;
    sortedForSeed.forEach((code, idx) => {
      const term = termByCode.get(code);
      const isRoot = term?.kind === 'entity' && !term.parent;
      const ringRadius = isRoot ? 95 : 195 + (idx % 3) * 42;
      const angle = (2 * Math.PI * idx) / total;
      initialPosByCode.set(code, {
        x: Math.round(370 + ringRadius * Math.cos(angle)),
        y: Math.round(290 + ringRadius * Math.sin(angle)),
      });
    });
  }

  const nodes: AtlasGraphNode[] = orderedCodes.map((code) => {
    const term = termByCode.get(code)!;
    if (term.kind === 'entity') entityNodeCount += 1;
    if (term.kind === 'attribute') propertyNodeCount += 1;

    const isPrimaryFocus = primarySelectedCodes.has(code);
    const isNeighbor = highlightedNodeCodes.has(code);
    const isLandmark = landmarkCodes.has(code);
    const isDeprecated = term.lifecycle_status === 'deprecated';
    const diffOp = diffOpByCode.get(code);

    const showNodeLabel =
      showAllLabels ||
      Boolean(diffOp) ||
      !isDenseFullGraph ||
      isNeighbor ||
      isLandmark;

    let fill = pal.graphEntity;
    let borderColor = pal.bgPanel;
    let borderWidth = isPrimaryFocus ? 2.5 : 1.5;
    let labelPrefix = '';
    if (diffOp === 'add') {
      fill = pal.diffAddBg;
      borderColor = pal.diffAdd;
      borderWidth = 2.5;
      labelPrefix = '[+新增] ';
    } else if (diffOp === 'modify') {
      fill = pal.diffModifyBg;
      borderColor = pal.diffModify;
      borderWidth = 2.5;
      labelPrefix = '[~修改] ';
    } else if (diffOp === 'deprecate' || diffOp === 'delete') {
      fill = pal.diffDeleteBg;
      borderColor = pal.diffDelete;
      borderWidth = 2.5;
      labelPrefix = '[-废弃] ';
    } else if (isDeprecated) {
      fill = pal.graphDeprecated;
    } else if (term.kind === 'relation') {
      fill = pal.graphRelation;
    } else if (term.kind === 'parameter') {
      fill = pal.graphParameter;
    } else if (term.kind === 'attribute') {
      fill = pal.graphAttribute;
    }

    if (isPrimaryFocus && !diffOp) {
      borderColor = pal.textPrimary;
    }

    let symbolSize: number;
    if (focusMode) {
      symbolSize = diffOp || isPrimaryFocus ? 34 : isNeighbor ? 24 : 15;
    } else if (isDenseFullGraph) {
      if (diffOp || isPrimaryFocus) symbolSize = 26;
      else if (term.kind === 'attribute') symbolSize = isNeighbor ? 13 : 9;
      else if (isNeighbor) symbolSize = 17;
      else if (isLandmark) symbolSize = 15;
      else symbolSize = 11.5;
    } else {
      symbolSize = diffOp || isPrimaryFocus ? 28 : term.kind === 'attribute' ? 13 : 18;
    }

    const hasActiveHighlight = highlightedNodeCodes.size > 0;
    const nodeOpacity =
      isDenseFullGraph && hasActiveHighlight && !isNeighbor && !diffOp ? 0.52 : 1;

    const seedPos = initialPosByCode.get(code);

    return {
      id: code,
      code,
      name: term.name,
      kind: term.kind,
      module: term.module ?? '',
      ...(seedPos ? { x: seedPos.x, y: seedPos.y } : {}),
      symbol:
        term.kind === 'relation'
          ? 'diamond'
          : term.kind === 'attribute'
            ? 'roundRect'
            : 'circle',
      symbolSize,
      itemStyle: {
        color: fill,
        borderColor,
        borderWidth,
        borderType: diffOp === 'deprecate' || diffOp === 'delete' ? 'dashed' : 'solid',
        opacity: nodeOpacity,
      },
      label: {
        show: showNodeLabel,
        position: 'right',
        color: pal.textPrimary,
        fontFamily: pal.fontSans,
        fontWeight: diffOp || isPrimaryFocus ? 600 : 400,
        fontSize: diffOp || isPrimaryFocus ? 12 : 11,
        formatter: () => {
          const raw = `${labelPrefix}${term.name}`;
          return raw.length > 18 ? `${raw.slice(0, 18)}…` : raw;
        },
      },
      emphasis: {
        label: {
          show: true,
        },
      },
    };
  });

  const hasEdgeHighlight = highlightedEdgeKeys.size > 0;
  const links: AtlasGraphLink[] = edges.map((e) => {
    const srcOp = diffOpByCode.get(e.source);
    const tgtOp = diffOpByCode.get(e.target);
    const isHighlightedEdge = highlightedEdgeKeys.has(e.key);
    const showEdgeLabel =
      showAllLabels ||
      (!isDenseFullGraph && isHighlightedEdge) ||
      (activeTerm?.kind === 'relation' && isHighlightedEdge);

    let edgeColor =
      srcOp === 'add' || tgtOp === 'add'
        ? pal.diffAdd
        : srcOp === 'deprecate' || tgtOp === 'deprecate' || srcOp === 'delete' || tgtOp === 'delete'
          ? pal.diffDelete
          : srcOp === 'modify' || tgtOp === 'modify'
            ? pal.diffModify
            : e.kind === 'inherit'
              ? pal.accent
              : e.kind === 'prop'
                ? pal.graphAttribute
                : pal.graphEdge;

    if (!focusMode && isHighlightedEdge && !srcOp && !tgtOp) {
      edgeColor =
        activeTerm?.kind === 'relation'
          ? pal.graphRelation
          : e.kind === 'inherit'
            ? pal.accent
            : pal.textPrimary;
    }

    const width =
      srcOp || tgtOp || isHighlightedEdge
        ? 2.0
        : isDenseFullGraph
          ? 1.05
          : e.kind === 'rel'
            ? 1.5
            : 1.25;

    const opacity =
      isDenseFullGraph && !isHighlightedEdge && !srcOp && !tgtOp
        ? hasEdgeHighlight
          ? 0.24
          : 0.42
        : 0.92;

    return {
      source: e.source,
      target: e.target,
      relationLabel: e.label,
      lineStyle: {
        color: edgeColor,
        width,
        type: e.kind === 'inherit' || e.kind === 'prop' ? 'dashed' : 'solid',
        curveness: 0.12,
        opacity,
      },
      label: {
        show: showEdgeLabel,
        formatter: e.label,
        fontSize: 10,
        color: pal.textSecondary,
      },
      emphasis: {
        label: {
          show: true,
        },
      },
    };
  });

  let summaryText: string;
  if (focusMode) {
    summaryText = `邻域聚焦 · ${nodes.length} 节点（围绕 ${focusTermName || '当前概念'}）`;
  } else if (expandProperties) {
    summaryText = `关系图 · ${entityNodeCount} / ${totalEntityPoolCount} 实体 + ${propertyNodeCount} 属性（${links.length} 连线）`;
  } else {
    summaryText = `关系图 · ${entityNodeCount} / ${totalEntityPoolCount} 实体（${links.length} 连线）`;
  }

  return {
    mode: focusMode ? 'focus' : 'full',
    nodes,
    links,
    focusCode: focusCandidate,
    focusTermName,
    entityNodeCount,
    propertyNodeCount,
    totalEntityPoolCount,
    summaryText,
  };
}
