import type { EdgeData, NodeData } from '@antv/g6';
import type {
  AtlasModuleId,
  EntityType,
  OntologyBundle,
  PatchEntry,
  PropertyDef,
  UnifiedTermItem,
} from '../../types/ontology';
import { getSpiralStagePalette } from '../../styles/themeTokens';
import {
  VIRTUAL_MODULE_PREFIX,
  projectForestToVisibleGraph,
  type HierarchyForest,
} from '../atlasHierarchyFolding';
import { stripModulePrefix } from '../termHelpers';
import {
  computeSpiralPartitionLayout,
  type SpiralNodePlacement,
} from './atlasSpiralClusterLayout';
import {
  diffBadgeForOp,
  diffFillForOp,
  diffStrokeForOp,
  estimateTextWidth,
  truncateText,
  type AtlasG6EdgeMeta,
  type AtlasG6GraphResult,
  type AtlasG6NodeMeta,
  type YongxinOntologyIndex,
} from './atlasYongxinTypesAndIndex';

/**
 * Legacy-compatible layout accessor backed by the 8-partition 360-degree steady spiral layout.
 */
export function getPureInheritanceCeladonLayout(
  _entities: EntityType[],
  forest: HierarchyForest,
): {
  posById: Map<string, { x: number; y: number }>;
  bounds: { minX: number; maxX: number; minY: number; maxY: number };
} {
  const entries = Array.from(forest.nodesById.values()).map((node) => ({
    node,
    isCollapsed: false,
    hiddenEntityCount: 0,
  }));
  const res = computeSpiralPartitionLayout({
    visibleEntries: entries,
    forest,
    showAllLabels: false,
  });
  const posById = new Map<string, { x: number; y: number }>();
  for (const [id, pl] of res.placements.entries()) {
    posById.set(id, { x: pl.x, y: pl.y });
  }
  return { posById, bounds: res.masterBounds };
}

type LabelPlacement = 'bottom' | 'top' | 'right' | 'left';
interface LabelBoxCfg {
  placement: LabelPlacement;
  offsetX: number;
  offsetY: number;
}
interface BoxRect {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

function boxesOverlap(a: BoxRect, b: BoxRect, pad = 2): boolean {
  return !(
    a.x1 + pad < b.x0 ||
    a.x0 > b.x1 + pad ||
    a.y1 + pad < b.y0 ||
    a.y0 > b.y1 + pad
  );
}

function makeLabelBox(
  pos: { x: number; y: number },
  r: number,
  w: number,
  h: number,
  cfg: LabelBoxCfg,
): BoxRect {
  if (cfg.placement === 'bottom') {
    return {
      x0: pos.x + cfg.offsetX - w / 2,
      y0: pos.y + r + cfg.offsetY,
      x1: pos.x + cfg.offsetX + w / 2,
      y1: pos.y + r + cfg.offsetY + h,
    };
  }
  if (cfg.placement === 'top') {
    return {
      x0: pos.x + cfg.offsetX - w / 2,
      y0: pos.y - r - cfg.offsetY - h,
      x1: pos.x + cfg.offsetX + w / 2,
      y1: pos.y - r - cfg.offsetY,
    };
  }
  if (cfg.placement === 'right') {
    return {
      x0: pos.x + r + cfg.offsetX,
      y0: pos.y + cfg.offsetY - h / 2,
      x1: pos.x + r + cfg.offsetX + w,
      y1: pos.y + cfg.offsetY + h / 2,
    };
  }
  return {
    x0: pos.x - r - cfg.offsetX - w,
    y0: pos.y + cfg.offsetY - h / 2,
    x1: pos.x - r - cfg.offsetX,
    y1: pos.y + cfg.offsetY + h / 2,
  };
}

function preferredOutwardCandidates(pl: SpiralNodePlacement): LabelBoxCfg[] {
  if (pl.tier === 0) {
    return [
      { placement: 'bottom', offsetX: 0, offsetY: 5 },
      { placement: 'top', offsetX: 0, offsetY: 5 },
    ];
  }
  const cosA = Math.cos(pl.angleFromCore);
  const sinA = Math.sin(pl.angleFromCore);
  const ordered: LabelBoxCfg[] = [];

  if (Math.abs(cosA) > 0.52) {
    const primary: LabelPlacement = cosA > 0 ? 'right' : 'left';
    const secondary: LabelPlacement = sinA >= 0 ? 'bottom' : 'top';
    const tertiary: LabelPlacement = sinA >= 0 ? 'top' : 'bottom';
    const opposite: LabelPlacement = cosA > 0 ? 'left' : 'right';
    ordered.push(
      { placement: primary, offsetX: 6, offsetY: 0 },
      { placement: secondary, offsetX: 0, offsetY: 4 },
      { placement: tertiary, offsetX: 0, offsetY: 4 },
      { placement: primary, offsetX: 8, offsetY: sinA >= 0 ? 15 : -15 },
      { placement: primary, offsetX: 8, offsetY: sinA >= 0 ? -15 : 15 },
      { placement: secondary, offsetX: 0, offsetY: 20 },
      { placement: opposite, offsetX: 6, offsetY: 0 },
      { placement: tertiary, offsetX: 0, offsetY: 20 },
    );
  } else {
    const primary: LabelPlacement = sinA >= 0 ? 'bottom' : 'top';
    const secondary: LabelPlacement = cosA >= 0 ? 'right' : 'left';
    const tertiary: LabelPlacement = cosA >= 0 ? 'left' : 'right';
    const opposite: LabelPlacement = sinA >= 0 ? 'top' : 'bottom';
    ordered.push(
      { placement: primary, offsetX: 0, offsetY: 4 },
      { placement: secondary, offsetX: 6, offsetY: 0 },
      { placement: tertiary, offsetX: 6, offsetY: 0 },
      { placement: primary, offsetX: 0, offsetY: 20 },
      { placement: secondary, offsetX: 8, offsetY: sinA >= 0 ? 14 : -14 },
      { placement: tertiary, offsetX: 8, offsetY: sinA >= 0 ? 14 : -14 },
      { placement: opposite, offsetX: 0, offsetY: 4 },
      { placement: primary, offsetX: 0, offsetY: 34 },
    );
  }
  return ordered;
}

/**
 * Build Lens 3 (`实体类型`) G6 GraphData using the 8-partition 360-degree steady spiral layout:
 * - Zero cross-partition tugging: nodes stay symmetrically anchored around their own partition core.
 * - Ontic partitions use celadon tokens; Epistemic partitions use warm copper tokens.
 * - Zero hardcoded #hex colors: 100% resolved from tokens.css CSS variables.
 */
export function buildAtlasCeladonEntityGraph(params: {
  bundle: OntologyBundle | null;
  index: YongxinOntologyIndex;
  filteredEntities: EntityType[];
  activeTerm: UnifiedTermItem | null;
  expandProperties: boolean;
  overlayRelations: boolean;
  showDeprecated: boolean;
  showAllLabels: boolean;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
  forest: HierarchyForest;
  collapsedIds: ReadonlySet<string>;
  draggedPositions?: ReadonlyMap<string, { x: number; y: number }>;
  termToPrimary?: ReadonlyMap<string, AtlasModuleId>;
}): AtlasG6GraphResult {
  const {
    bundle,
    index,
    filteredEntities,
    activeTerm,
    expandProperties,
    overlayRelations,
    showDeprecated,
    showAllLabels,
    diffOpByCode,
    forest,
    collapsedIds,
    draggedPositions,
    termToPrimary,
  } = params;

  const palette = getSpiralStagePalette();
  const filteredEntityCodes = new Set(filteredEntities.map((e) => e.code));

  const projection = projectForestToVisibleGraph({
    forest,
    collapsedIds,
    allowedEntityCodes: filteredEntityCodes,
    relations: overlayRelations ? index.relations : [],
    showRollupEdges: overlayRelations,
  });

  const visibleEntries = projection.visibleNodes;
  const selectedEntityCode =
    activeTerm?.kind === 'entity' ? activeTerm.code : null;

  const spiralLayout = computeSpiralPartitionLayout({
    visibleEntries,
    forest,
    termToPrimary,
    showAllLabels,
    draggedPositions,
  });

  const labelPlacementById = new Map<string, LabelBoxCfg>();
  const labelVisibleIds = new Set<string>();
  const placedBoxes: BoxRect[] = [];

  const prioritized = [...visibleEntries].sort((a, b) => {
    if (a.node.id === selectedEntityCode) return -1;
    if (b.node.id === selectedEntityCode) return 1;
    const diffA = diffOpByCode.has(a.node.id) ? 1 : 0;
    const diffB = diffOpByCode.has(b.node.id) ? 1 : 0;
    if (diffA !== diffB) return diffB - diffA;
    const tierA = spiralLayout.placements.get(a.node.id)?.tier ?? 2;
    const tierB = spiralLayout.placements.get(b.node.id)?.tier ?? 2;
    if (tierA !== tierB) return tierA - tierB;
    const colA = a.isCollapsed ? 1 : 0;
    const colB = b.isCollapsed ? 1 : 0;
    if (colA !== colB) return colB - colA;
    return b.node.totalEntityDescendants - a.node.totalEntityDescendants;
  });

  for (const entry of prioritized) {
    const fNode = entry.node;
    const pl = spiralLayout.placements.get(fNode.id);
    if (!pl) continue;
    const isSel = fNode.id === selectedEntityCode;
    const isDiff = diffOpByCode.has(fNode.id);
    const isCore = pl.tier === 0;
    const directHiddenCount = entry.hiddenDirectChildCount;
    const cleanName = stripModulePrefix(fNode.name) || fNode.name;
    const label =
      directHiddenCount > 0
        ? `${truncateText(cleanName, 12)} (+${directHiddenCount})`
        : truncateText(cleanName, 13);
    const fs = isCore ? 12.5 : isSel ? 12.5 : pl.tier === 1 ? 11.5 : 10.5;
    const w = estimateTextWidth(label, fs) + 12;
    const h = fs + 7;
    const r = isSel ? 17 : isCore ? 15 : pl.tier === 1 ? 11.5 : 8.5;
    const candidates = preferredOutwardCandidates(pl);

    if (showAllLabels) {
      let chosen = candidates[0];
      let chosenBox = makeLabelBox(pl, r, w, h, chosen);
      for (const cand of candidates) {
        const box = makeLabelBox(pl, r, w, h, cand);
        if (!placedBoxes.some((b) => boxesOverlap(box, b, 2))) {
          chosen = cand;
          chosenBox = box;
          break;
        }
      }
      labelPlacementById.set(fNode.id, chosen);
      labelVisibleIds.add(fNode.id);
      placedBoxes.push(chosenBox);
    } else {
      let placedCfg: LabelBoxCfg | null = null;
      let placedBox: BoxRect | null = null;
      for (const cand of candidates.slice(0, isCore ? 2 : 4)) {
        const box = makeLabelBox(pl, r, w, h, cand);
        if (!placedBoxes.some((b) => boxesOverlap(box, b, 3))) {
          placedCfg = cand;
          placedBox = box;
          break;
        }
      }
      if (isSel || isDiff || isCore) {
        const finalCfg = placedCfg ?? candidates[0];
        const finalBox = placedBox ?? makeLabelBox(pl, r, w, h, finalCfg);
        labelPlacementById.set(fNode.id, finalCfg);
        labelVisibleIds.add(fNode.id);
        placedBoxes.push(finalBox);
      } else if (placedCfg && placedBox) {
        labelPlacementById.set(fNode.id, placedCfg);
        labelVisibleIds.add(fNode.id);
        placedBoxes.push(placedBox);
      }
    }
  }

  const nodes: NodeData[] = [];
  const edges: EdgeData[] = [];
  const nodeMetaById = new Map<string, AtlasG6NodeMeta>();
  const edgeMetaById = new Map<string, AtlasG6EdgeMeta>();
  const renderedNodeIds = new Set<string>();
  let renderedRealEntityCount = 0;
  let renderedVirtualModCount = 0;
  let propertyNodeCount = 0;
  const masterBounds = { ...spiralLayout.masterBounds };

  for (const entry of visibleEntries) {
    const fNode = entry.node;
    const id = fNode.id;
    const pl = spiralLayout.placements.get(id);
    if (!pl) continue;

    const isSelected = id === selectedEntityCode;
    const isCore = pl.tier === 0;
    const isEpistemic = pl.domain === 'epistemic';
    const diffOp = diffOpByCode.get(id);
    const hiddenCount = entry.hiddenEntityCount;
    const directHiddenCount = entry.hiddenDirectChildCount;
    const hasFoldable = fNode.childIds.length > 0;
    const isCollapsed = entry.isCollapsed;
    const showLabel = labelVisibleIds.has(id);
    const lblCfg = labelPlacementById.get(id);

    const cleanName = stripModulePrefix(fNode.name) || fNode.name;
    const cleanModule = stripModulePrefix(fNode.module);

    const size = isSelected
      ? 30
      : isCore
        ? 26
        : isCollapsed && directHiddenCount > 0
          ? 22
          : pl.tier === 1
            ? 18
            : 13;

    const labelStr =
      isCollapsed && directHiddenCount > 0
        ? `${truncateText(cleanName, 12)} (+${directHiddenCount})`
        : truncateText(cleanName, 13);

    const domainBaseFill = isEpistemic
      ? isCore
        ? palette.epistemicCore
        : pl.tier === 1
          ? palette.epistemicHub
          : palette.epistemicLeaf
      : isCore
        ? palette.onticCore
        : pl.tier === 1
          ? palette.onticHub
          : palette.onticLeaf;

    const coreAccentText = isEpistemic ? palette.epistemicCore : palette.onticCore;
    const coreBorderCol = isEpistemic ? palette.epistemicBorder : palette.onticBorder;

    nodeMetaById.set(id, {
      id,
      code: id,
      name: cleanName,
      kind: fNode.isVirtualModule ? 'virtual_module' : 'entity',
      module: cleanModule,
      partitionId: pl.partitionId,
      isVirtualModule: fNode.isVirtualModule,
      hasFoldableChildren: hasFoldable,
      isCollapsed,
      hiddenDescendantCount: hiddenCount,
      hiddenDirectChildCount: directHiddenCount,
      diffOp,
    });

    renderedNodeIds.add(id);
    if (fNode.isVirtualModule) {
      renderedVirtualModCount += 1;
    } else {
      renderedRealEntityCount += 1;
    }

    nodes.push({
      id,
      type: 'circle',
      states: [],
      style: {
        x: pl.x,
        y: pl.y,
        size,
        fill: diffFillForOp(diffOp, domainBaseFill),
        stroke: isSelected
          ? palette.selectedGold
          : diffOp
            ? palette.bgRaised
            : isCore
              ? palette.bgRaised
              : palette.bgRaised,
        lineWidth: isSelected ? 3.5 : isCore ? 2.2 : 1.5,
        halo: isSelected || isCore,
        haloStroke: isSelected ? palette.selectedGold : coreBorderCol,
        haloLineWidth: isSelected ? 6 : 4,
        haloStrokeOpacity: isSelected ? 0.34 : 0.28,
        cursor: 'pointer',
        zIndex: isSelected ? 32 : isCore ? 22 : isCollapsed ? 18 : 10,
        labelText: showLabel ? labelStr : '',
        labelPlacement: lblCfg?.placement ?? 'bottom',
        labelOffsetX:
          lblCfg?.placement === 'left'
            ? -lblCfg.offsetX
            : lblCfg?.offsetX ?? 0,
        labelOffsetY:
          lblCfg?.placement === 'top'
            ? -lblCfg.offsetY
            : lblCfg?.offsetY ?? 4,
        labelFill: isSelected
          ? palette.ink
          : diffOp
            ? diffStrokeForOp(diffOp, palette.ink)
            : isCore
              ? coreAccentText
              : palette.ink,
        labelFontSize: isCore ? 12.5 : isSelected ? 12.5 : pl.tier === 1 ? 11.5 : 10.5,
        labelFontWeight: isCore || isSelected || isCollapsed || Boolean(diffOp) ? 700 : 500,
        labelFontFamily: palette.fontSans,
        labelBackground: showLabel,
        labelBackgroundFill: palette.bgRaised,
        labelBackgroundFillOpacity: isCore ? 0.96 : 0.9,
        labelBackgroundStroke: isCore ? coreBorderCol : palette.line,
        labelBackgroundLineWidth: isCore ? 1 : 0.75,
        labelBackgroundRadius: 5,
        labelPadding: isCore ? [2, 6] : [1, 5],
        badges: diffBadgeForOp(diffOp),
        badgeFontSize: 9,
        badgePadding: [1, 4],
      },
    });
  }

  for (const link of projection.structuralLinks) {
    if (!renderedNodeIds.has(link.sourceId) || !renderedNodeIds.has(link.targetId)) continue;
    const srcPl = spiralLayout.placements.get(link.sourceId);
    const tgtPl = spiralLayout.placements.get(link.targetId);
    const samePartition =
      srcPl && tgtPl && srcPl.partitionId === tgtPl.partitionId;
    const isEpistemic = (tgtPl ?? srcPl)?.domain === 'epistemic';
    const spin = (tgtPl ?? srcPl)?.spin ?? 1;

    const edgeId = `inh::${link.key}`;
    edgeMetaById.set(edgeId, {
      id: edgeId,
      source: link.sourceId,
      target: link.targetId,
      label: link.isVirtualModuleLink ? '分区主核 → 核心类' : '上位类 → 子类',
      kind: 'inherit',
      isRollup: false,
    });
    edges.push({
      id: edgeId,
      source: link.sourceId,
      target: link.targetId,
      type: 'quadratic',
      states: [],
      style: {
        stroke: isEpistemic ? palette.epistemicEdge : palette.onticEdge,
        lineWidth: link.isVirtualModuleLink ? 1.45 : 1.1,
        strokeOpacity: samePartition ? (link.isVirtualModuleLink ? 0.52 : 0.38) : 0.22,
        curveOffset: samePartition ? spin * 14 : 30,
        endArrow: true,
        endArrowSize: 4.5,
        endArrowType: 'vee',
        zIndex: 3,
      },
    });
  }

  if (overlayRelations) {
    for (const d of projection.directRelationEdges) {
      if (!renderedNodeIds.has(d.sourceCode) || !renderedNodeIds.has(d.targetCode)) continue;
      if (d.sourceCode === d.targetCode) continue;
      const srcPl = spiralLayout.placements.get(d.sourceCode);
      const tgtPl = spiralLayout.placements.get(d.targetCode);
      const isCrossPartition =
        !srcPl || !tgtPl || srcPl.partitionId !== tgtPl.partitionId;

      const edgeId = `rel::${d.key}`;
      edgeMetaById.set(edgeId, {
        id: edgeId,
        source: d.sourceCode,
        target: d.targetCode,
        label: d.relName,
        kind: 'rel',
        isRollup: false,
      });
      edges.push({
        id: edgeId,
        source: d.sourceCode,
        target: d.targetCode,
        type: 'quadratic',
        states: [],
        style: {
          stroke: palette.crossArc,
          lineWidth: isCrossPartition ? 1.15 : 1.3,
          strokeOpacity: isCrossPartition ? 0.24 : 0.42,
          curveOffset: isCrossPartition ? 36 : 20,
          endArrow: true,
          endArrowSize: 5,
          endArrowType: 'vee',
          zIndex: 4,
        },
      });
    }

    for (const r of projection.rolledUpEdges) {
      if (!renderedNodeIds.has(r.sourceId) || !renderedNodeIds.has(r.targetId)) continue;
      const edgeId = `roll::${r.key}`;
      edgeMetaById.set(edgeId, {
        id: edgeId,
        source: r.sourceId,
        target: r.targetId,
        label: r.relationNames.slice(0, 3).join('、'),
        kind: 'rollup',
        isRollup: true,
        rollupSummary: r,
      });
      edges.push({
        id: edgeId,
        source: r.sourceId,
        target: r.targetId,
        type: 'quadratic',
        states: [],
        style: {
          stroke: palette.crossArc,
          lineWidth: Math.min(2.4, 1.2 + Math.log2(r.count + 1) * 0.38),
          lineDash: [5, 4],
          strokeOpacity: 0.34,
          curveOffset: 34,
          endArrow: true,
          endArrowSize: 5.5,
          endArrowType: 'vee',
          labelText: r.count > 1 ? `×${r.count}` : '',
          labelFontSize: 10,
          labelFill: palette.epistemicCore,
          labelBackground: r.count > 1,
          labelBackgroundFill: palette.bgPanel,
          labelBackgroundRadius: 6,
          labelPadding: [1, 4],
          zIndex: 5,
        },
      });
    }
  }

  if (expandProperties && bundle) {
    const allProps = bundle.properties.filter(
      (p) => showDeprecated || p.lifecycle_status !== 'deprecated',
    );
    const propAttachments = new Map<string, PropertyDef[]>();
    const includedProps = new Set<string>();

    for (const p of allProps) {
      const visOwners = (p.owners ?? []).filter(
        (dom) =>
          renderedNodeIds.has(dom) &&
          spiralLayout.placements.has(dom) &&
          !dom.startsWith(VIRTUAL_MODULE_PREFIX),
      );
      if (visOwners.length === 0) continue;
      includedProps.add(p.code);
      const primaryOwner = visOwners[0];
      if (!propAttachments.has(primaryOwner)) propAttachments.set(primaryOwner, []);
      propAttachments.get(primaryOwner)!.push(p);

      for (const owner of visOwners) {
        const edgeId = `prop::${owner}->${p.code}`;
        edgeMetaById.set(edgeId, {
          id: edgeId,
          source: owner,
          target: p.code,
          label: '具有属性',
          kind: 'prop',
          isRollup: false,
        });
        edges.push({
          id: edgeId,
          source: owner,
          target: p.code,
          type: 'line',
          states: [],
          style: {
            stroke: palette.attribute,
            lineWidth: 1,
            lineDash: [3, 3],
            strokeOpacity: 0.56,
            zIndex: 2,
          },
        });
      }
    }

    propertyNodeCount = includedProps.size;

    for (const [ownerCode, props] of propAttachments.entries()) {
      const ownerPos = spiralLayout.placements.get(ownerCode);
      if (!ownerPos) continue;
      props.forEach((p, idx) => {
        const angle =
          ownerPos.angleFromCore +
          ((idx - (props.length - 1) / 2) * 0.55);
        const dist = 24 + (idx % 2) * 8;
        const px = Math.round((ownerPos.x + Math.cos(angle) * dist) * 10) / 10;
        const py = Math.round((ownerPos.y + Math.sin(angle) * dist) * 10) / 10;
        if (px - 36 < masterBounds.minX) masterBounds.minX = px - 36;
        if (px + 36 > masterBounds.maxX) masterBounds.maxX = px + 36;
        if (py - 24 < masterBounds.minY) masterBounds.minY = py - 24;
        if (py + 24 > masterBounds.maxY) masterBounds.maxY = py + 24;
        const isSel = activeTerm?.code === p.code;
        const diffOp = diffOpByCode.get(p.code);

        renderedNodeIds.add(p.code);
        nodeMetaById.set(p.code, {
          id: p.code,
          code: p.code,
          name: p.name,
          kind: 'attribute',
          module: stripModulePrefix(p.module),
          partitionId: ownerPos.partitionId,
          isVirtualModule: false,
          hasFoldableChildren: false,
          isCollapsed: false,
          hiddenDescendantCount: 0,
          diffOp,
        });

        nodes.push({
          id: p.code,
          type: 'circle',
          states: [],
          style: {
            x: px,
            y: py,
            size: isSel ? 16 : 10,
            fill: diffFillForOp(diffOp, palette.attribute),
            stroke: isSel ? palette.selectedGold : palette.bgRaised,
            lineWidth: isSel ? 2.8 : 1.3,
            cursor: 'pointer',
            zIndex: isSel ? 28 : 8,
            labelText: isSel || showAllLabels ? truncateText(p.name, 10) : '',
            labelPlacement: 'bottom',
            labelOffsetY: 2,
            labelFill: palette.inkSoft,
            labelFontSize: 10,
            labelFontFamily: palette.fontSans,
            labelBackground: isSel || showAllLabels,
            labelBackgroundFill: palette.bgRaised,
            labelBackgroundRadius: 4,
            labelPadding: [1, 4],
          },
        });
      });
    }
  }

  const safeEdges = edges.filter(
    (e) => renderedNodeIds.has(String(e.source)) && renderedNodeIds.has(String(e.target)),
  );

  const totalPool = filteredEntities.length;
  const visibleRealEntityCount = renderedRealEntityCount;
  const virtualModCount = renderedVirtualModCount;
  const hiddenCount = Math.max(0, totalPool - visibleRealEntityCount);
  const propClause = propertyNodeCount > 0 ? ` + ${propertyNodeCount} 属性` : '';
  const foldClause = hiddenCount > 0 ? `（已收起 ${hiddenCount} 个下层实体）` : '';

  const totalDirectNextLayer = visibleEntries.reduce(
    (sum, entry) => sum + (entry.isCollapsed ? entry.hiddenDirectChildCount : 0),
    0,
  );
  const summaryText =
    visibleRealEntityCount === 0 && virtualModCount > 0
      ? `实体类型 · ${virtualModCount} 个分区主核（直属下一层实体 ${totalDirectNextLayer} 个，共 ${totalPool} 实体，双击展开下一层）`
      : `实体类型 · ${visibleRealEntityCount} / ${totalPool} 实体${propClause}（${safeEdges.length} 连线）${foldClause}`;

  return {
    mode: 'entity',
    data: { nodes, edges: safeEdges },
    focusCode: selectedEntityCode,
    focusTermName: activeTerm?.name ?? '',
    entityNodeCount: visibleRealEntityCount,
    hiddenEntityCount: hiddenCount,
    propertyNodeCount,
    totalEntityPoolCount: totalPool,
    edgeCount: safeEdges.length,
    summaryText,
    masterBounds,
    clusterBoundsByNodeId: spiralLayout.clusterBoundsByNodeId,
    nodeMetaById,
    edgeMetaById,
  };
}
