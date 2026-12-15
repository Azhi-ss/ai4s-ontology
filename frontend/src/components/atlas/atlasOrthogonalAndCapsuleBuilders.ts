import type { EdgeData, NodeData } from '@antv/g6';
import type { PatchEntry } from '../../types/ontology';
import {
  ATLAS_FONT_SANS,
  YONGXIN_PALETTE,
  diffBadgeForOp,
  diffStrokeForOp,
  estimateTextWidth,
  isRemovalOp,
  truncateText,
  type AllowedRelationEdge,
  type AtlasG6EdgeMeta,
  type AtlasG6GraphResult,
  type AtlasG6NodeMeta,
  type OrthogonalCardEdge,
  type OrthogonalCardLayoutNode,
  type OrthogonalTreeLayoutResult,
  type ResolvedAttributeItem,
  type YongxinOntologyIndex,
} from './atlasYongxinTypesAndIndex';

/**
 * Deterministic orthogonal card-tree layout for Lens 1 (`继承与属性树`).
 */
export function layoutOrthogonalTreeCards(params: {
  index: YongxinOntologyIndex;
  rootCodes: string[];
  allowedSet: ReadonlySet<string> | null;
  collapsedSet: ReadonlySet<string>;
  showAttributes: boolean;
  includeInheritedAttributes: boolean;
}): OrthogonalTreeLayoutResult {
  const {
    index,
    rootCodes,
    allowedSet,
    collapsedSet,
    showAttributes,
    includeInheritedAttributes,
  } = params;

  const CARD_W = 228;
  const H_GAP = 28;
  const V_GAP = 42;
  const PAD_X = 28;
  const PAD_Y = 24;
  const MAX_VISIBLE_ATTRS = 7;

  const getCardAttrs = (code: string): ResolvedAttributeItem[] => {
    if (!showAttributes) return [];
    return includeInheritedAttributes
      ? index.allAttrsByEntity.get(code) ?? []
      : index.directAttrsByEntity.get(code) ?? [];
  };

  const estimateCardHeight = (code: string, hasHiddenButton: boolean): number => {
    const attrs = getCardAttrs(code);
    const headerH = 54;
    const footerH = hasHiddenButton ? 28 : 8;
    if (!showAttributes) return headerH + footerH;
    if (attrs.length === 0) return headerH + 26 + footerH;
    const shownRows = Math.min(attrs.length, MAX_VISIBLE_ATTRS);
    const overflowRow = attrs.length > MAX_VISIBLE_ATTRS ? 20 : 0;
    return headerH + 10 + shownRows * 22 + overflowRow + footerH;
  };

  const visibleChildren = (code: string): string[] => {
    if (collapsedSet.has(code)) return [];
    const raw = index.childrenByCode.get(code) ?? [];
    return allowedSet ? raw.filter((c) => allowedSet.has(c)) : raw;
  };

  const subtreeWidth = new Map<string, number>();
  const measureWidth = (code: string, seen: Set<string>): number => {
    const kids = visibleChildren(code).filter((c) => !seen.has(c));
    if (kids.length === 0) {
      subtreeWidth.set(code, CARD_W);
      return CARD_W;
    }
    let sum = 0;
    for (let i = 0; i < kids.length; i += 1) {
      const next = new Set(seen);
      next.add(kids[i]);
      sum += measureWidth(kids[i], next);
      if (i > 0) sum += H_GAP;
    }
    const w = Math.max(CARD_W, sum);
    subtreeWidth.set(code, w);
    return w;
  };

  const validRoots = rootCodes.filter(
    (r) => index.entityByCode.has(r) && (!allowedSet || allowedSet.has(r)),
  );
  for (const r of validRoots) {
    measureWidth(r, new Set([r]));
  }

  const cards: OrthogonalCardLayoutNode[] = [];
  const cardByCode = new Map<string, OrthogonalCardLayoutNode>();
  const edges: OrthogonalCardEdge[] = [];

  const placeSubtree = (
    code: string,
    leftX: number,
    topY: number,
    parentCode: string | null,
    seen: Set<string>,
  ): number => {
    const entity = index.entityByCode.get(code);
    if (!entity) return topY;

    const allKids = index.childrenByCode.get(code) ?? [];
    const visKids = visibleChildren(code).filter((c) => !seen.has(c));
    const hasChildren = allKids.length > 0;
    const isCollapsed = hasChildren && visKids.length === 0;
    const hiddenDescendantCount = isCollapsed
      ? index.descendantCountByCode.get(code) ?? allKids.length
      : Math.max(0, allKids.length - visKids.length);

    const width = CARD_W;
    const height = estimateCardHeight(code, hasChildren);
    const spanW = subtreeWidth.get(code) ?? CARD_W;
    const x = Math.round(leftX + (spanW - CARD_W) / 2);
    const y = Math.round(topY);

    const card: OrthogonalCardLayoutNode = {
      code,
      entity,
      x,
      y,
      width,
      height,
      parentCode,
      attrs: getCardAttrs(code),
      hasChildren,
      isCollapsed,
      hiddenDescendantCount,
    };
    cards.push(card);
    cardByCode.set(code, card);

    let maxBottom = y + height;
    if (visKids.length > 0) {
      const childrenTotalW =
        visKids.reduce((acc, k) => acc + (subtreeWidth.get(k) ?? CARD_W), 0) +
        H_GAP * (visKids.length - 1);
      let cursorX = leftX + (spanW - childrenTotalW) / 2;
      const childTopY = y + height + V_GAP;

      for (const kid of visKids) {
        const next = new Set(seen);
        next.add(kid);
        const kidBottom = placeSubtree(kid, cursorX, childTopY, code, next);
        if (kidBottom > maxBottom) maxBottom = kidBottom;
        cursorX += (subtreeWidth.get(kid) ?? CARD_W) + H_GAP;
      }
    }
    return maxBottom;
  };

  let rootCursorX = PAD_X;
  let globalMaxBottom = PAD_Y;
  for (const r of validRoots) {
    const b = placeSubtree(r, rootCursorX, PAD_Y, null, new Set([r]));
    if (b > globalMaxBottom) globalMaxBottom = b;
    rootCursorX += (subtreeWidth.get(r) ?? CARD_W) + H_GAP * 1.8;
  }

  for (const card of cards) {
    if (!card.parentCode) continue;
    const parent = cardByCode.get(card.parentCode);
    if (!parent) continue;
    const sx = Math.round(parent.x + parent.width / 2);
    const sy = Math.round(parent.y + parent.height);
    const tx = Math.round(card.x + card.width / 2);
    const ty = Math.round(card.y);
    const midY = Math.round(sy + (ty - sy) * 0.5);
    edges.push({
      key: `${parent.code}->${card.code}`,
      fromCode: parent.code,
      toCode: card.code,
      pathD: `M ${sx} ${sy} L ${sx} ${midY} L ${tx} ${midY} L ${tx} ${ty}`,
    });
  }

  return {
    cards,
    edges,
    totalWidth: Math.max(560, Math.round(rootCursorX + PAD_X)),
    totalHeight: Math.max(380, Math.round(globalMaxBottom + PAD_Y + 16)),
  };
}

/**
 * Build Lens 2 (`实体关系图`) G6 GraphData:
 * Celadon rounded-rect capsules (`#e3ede4` / `#296b68`) connected by copper/dashed curved relation arrows.
 */
export function buildAtlasCapsuleGraph(params: {
  index: YongxinOntologyIndex;
  activeEntityCode: string | null;
  relFilter: string;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
}): AtlasG6GraphResult {
  const { index, activeEntityCode, relFilter, diffOpByCode } = params;

  const isSpecificRelationOnly =
    relFilter !== 'all' &&
    (!activeEntityCode || !index.entityByCode.has(activeEntityCode));

  const relEdges = isSpecificRelationOnly
    ? index.allowedRelationsByRelCode(relFilter)
    : activeEntityCode && index.entityByCode.has(activeEntityCode)
      ? index.allowedRelationsForEntity(activeEntityCode, relFilter)
      : relFilter !== 'all'
        ? index.allowedRelationsByRelCode(relFilter)
        : [];

  const nodeCodes = new Set<string>();
  if (activeEntityCode && index.entityByCode.has(activeEntityCode)) {
    nodeCodes.add(activeEntityCode);
  }
  for (const e of relEdges) {
    nodeCodes.add(e.sourceCode);
    nodeCodes.add(e.targetCode);
  }

  const centerCode =
    activeEntityCode && nodeCodes.has(activeEntityCode)
      ? activeEntityCode
      : [...nodeCodes][0] ?? null;

  const incomingOnly: string[] = [];
  const outgoingOnly: string[] = [];
  const biOrOther: string[] = [];

  for (const code of nodeCodes) {
    if (code === centerCode) continue;
    const hasIn = relEdges.some(
      (e) => e.sourceCode === code && e.targetCode === centerCode,
    );
    const hasOut = relEdges.some(
      (e) => e.sourceCode === centerCode && e.targetCode === code,
    );
    if (hasIn && !hasOut) incomingOnly.push(code);
    else if (hasOut && !hasIn) outgoingOnly.push(code);
    else biOrOther.push(code);
  }

  const posByCode = new Map<string, { x: number; y: number }>();
  if (centerCode) {
    posByCode.set(centerCode, { x: 0, y: 0 });
  }

  const others = [...outgoingOnly, ...biOrOther, ...incomingOnly];
  const totalNeighbors = others.length;

  if (totalNeighbors > 0) {
    const rx = totalNeighbors <= 6 ? 235 : totalNeighbors <= 14 ? 295 : 355;
    const ry = totalNeighbors <= 6 ? 165 : totalNeighbors <= 14 ? 215 : 265;
    others.forEach((code, idx) => {
      const angle = (2 * Math.PI * idx) / totalNeighbors - Math.PI / 2;
      const ringScale = totalNeighbors > 12 && idx % 2 === 1 ? 1.17 : 1.0;
      posByCode.set(code, {
        x: Math.round(Math.cos(angle) * rx * ringScale),
        y: Math.round(Math.sin(angle) * ry * ringScale),
      });
    });
  }

  const nodes: NodeData[] = [];
  const nodeMetaById = new Map<string, AtlasG6NodeMeta>();
  let minX = -220;
  let maxX = 220;
  let minY = -160;
  let maxY = 160;

  for (const code of nodeCodes) {
    const ent = index.entityByCode.get(code);
    const name = ent?.name ?? code;
    const isCenter = code === centerCode;
    const diffOp = diffOpByCode.get(code);
    const pos = posByCode.get(code) ?? { x: 0, y: 0 };
    const textW = estimateTextWidth(truncateText(name, 14), isCenter ? 13.5 : 12.5);
    const width = Math.max(96, Math.min(204, textW + 30));
    const height = isCenter ? 40 : 36;

    if (pos.x - width / 2 < minX) minX = pos.x - width / 2;
    if (pos.x + width / 2 > maxX) maxX = pos.x + width / 2;
    if (pos.y - height / 2 < minY) minY = pos.y - height / 2;
    if (pos.y + height / 2 > maxY) maxY = pos.y + height / 2;

    nodeMetaById.set(code, {
      id: code,
      code,
      name,
      kind: 'entity',
      module: ent?.module ?? '',
      isVirtualModule: false,
      hasFoldableChildren: false,
      isCollapsed: false,
      hiddenDescendantCount: 0,
      diffOp,
    });

    nodes.push({
      id: code,
      type: 'rect',
      states: [],
      style: {
        x: pos.x,
        y: pos.y,
        size: [width, height],
        radius: 18,
        fill: isCenter
          ? YONGXIN_PALETTE.accent
          : diffOp === 'add'
            ? YONGXIN_PALETTE.diffAddBg
            : diffOp === 'modify'
              ? YONGXIN_PALETTE.diffModBg
              : isRemovalOp(diffOp)
                ? YONGXIN_PALETTE.diffDepBg
                : YONGXIN_PALETTE.capsuleFill,
        stroke: isCenter
          ? diffOp
            ? diffStrokeForOp(diffOp, YONGXIN_PALETTE.selectedGold)
            : '#1e524f'
          : diffStrokeForOp(diffOp, YONGXIN_PALETTE.capsuleStroke),
        lineWidth: isCenter || diffOp ? 2.2 : 1.35,
        shadowColor: isCenter ? 'rgba(41, 107, 104, 0.22)' : 'rgba(54, 45, 32, 0.06)',
        shadowBlur: isCenter ? 14 : 6,
        cursor: 'pointer',
        zIndex: isCenter ? 20 : 10,
        labelText: truncateText(name, 14),
        labelPlacement: 'center',
        labelFill: isCenter
          ? '#fffdf8'
          : diffOp
            ? diffStrokeForOp(diffOp, YONGXIN_PALETTE.capsuleText)
            : YONGXIN_PALETTE.capsuleText,
        labelFontSize: isCenter ? 13.5 : 12.5,
        labelFontWeight: isCenter ? 700 : 600,
        labelFontFamily: ATLAS_FONT_SANS,
        badges: diffBadgeForOp(diffOp),
        badgeFontSize: 9.5,
        badgePadding: [1, 5],
      },
    });
  }

  const pairBuckets = new Map<string, AllowedRelationEdge[]>();
  for (const e of relEdges) {
    const pairKey = [e.sourceCode, e.targetCode].sort().join('::');
    if (!pairBuckets.has(pairKey)) pairBuckets.set(pairKey, []);
    pairBuckets.get(pairKey)!.push(e);
  }

  const edges: EdgeData[] = [];
  const edgeMetaById = new Map<string, AtlasG6EdgeMeta>();

  for (const group of pairBuckets.values()) {
    group.forEach((e, idx) => {
      const isSelfLoop = e.sourceCode === e.targetCode;
      const centered = idx - (group.length - 1) / 2;
      const sign = e.sourceCode <= e.targetCode ? 1 : -1;
      const curveOffset = isSelfLoop
        ? 0
        : group.length === 1
          ? 18 * sign
          : (centered * 32 + (centered === 0 ? 12 : 0)) * sign;

      const stroke = e.inherited
        ? YONGXIN_PALETTE.inheritedRelEdge
        : YONGXIN_PALETTE.copperEdge;

      edgeMetaById.set(e.key, {
        id: e.key,
        source: e.sourceCode,
        target: e.targetCode,
        label: e.relName,
        kind: 'rel',
        inherited: e.inherited,
        isRollup: false,
      });

      edges.push({
        id: e.key,
        source: e.sourceCode,
        target: e.targetCode,
        type: isSelfLoop ? 'cubic' : 'quadratic',
        states: [],
        style: {
          stroke,
          lineWidth: e.inherited ? 1.3 : 1.75,
          lineDash: e.inherited ? [5, 4] : undefined,
          strokeOpacity: e.inherited ? 0.84 : 0.94,
          curveOffset: isSelfLoop ? undefined : curveOffset,
          loopPlacement: isSelfLoop ? 'top' : undefined,
          loopDist: isSelfLoop ? 54 : undefined,
          endArrow: true,
          endArrowSize: 7,
          endArrowType: 'vee',
          labelText: e.inherited ? `${e.relName} (继承)` : e.relName,
          labelFontSize: 11,
          labelFontWeight: e.inherited ? 500 : 600,
          labelFontFamily: ATLAS_FONT_SANS,
          labelFill: e.inherited ? '#6e685f' : '#69452c',
          labelBackground: true,
          labelBackgroundFill: YONGXIN_PALETTE.pillBackdrop,
          labelBackgroundStroke: YONGXIN_PALETTE.pillStroke,
          labelBackgroundLineWidth: 1,
          labelBackgroundRadius: 9,
          labelPadding: [2, 7],
          zIndex: e.inherited ? 4 : 7,
        },
      });
    });
  }

  const focusName = centerCode
    ? index.entityByCode.get(centerCode)?.name ?? centerCode
    : '';
  const directCount = relEdges.filter((e) => !e.inherited).length;
  const inheritedCount = relEdges.length - directCount;

  const summaryText =
    relEdges.length === 0
      ? `实体关系图 · ${focusName || '当前实体'} 暂无声明的业务关系（可切换左侧其他实体）`
      : `实体关系图 · 围绕「${focusName}」共 ${nodes.length} 个胶囊实体 · ${relEdges.length} 条关系（直接 ${directCount}${inheritedCount > 0 ? ` · 继承 ${inheritedCount}` : ''}）`;

  return {
    mode: 'connections',
    data: { nodes, edges },
    focusCode: centerCode,
    focusTermName: focusName,
    entityNodeCount: nodes.length,
    hiddenEntityCount: Math.max(0, index.entities.length - nodes.length),
    propertyNodeCount: 0,
    totalEntityPoolCount: index.entities.length,
    edgeCount: edges.length,
    summaryText,
    masterBounds: {
      minX: minX - 48,
      maxX: maxX + 48,
      minY: minY - 40,
      maxY: maxY + 40,
    },
    nodeMetaById,
    edgeMetaById,
  };
}
