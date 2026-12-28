import type {
  OrthogonalCardEdge,
  OrthogonalCardLayoutNode,
  OrthogonalTreeLayoutResult,
  ResolvedAttributeItem,
  YongxinOntologyIndex,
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

  const ROOT_GAP = Math.round(H_GAP * 1.5);
  const ROW_GAP = 56;
  const MAX_ROW_WIDTH = 1320;

  let rowCursorX = PAD_X;
  let rowTopY = PAD_Y;
  let rowMaxBottom = PAD_Y;
  let maxRowRight = PAD_X;
  let globalMaxBottom = PAD_Y;

  for (const r of validRoots) {
    const rWidth = subtreeWidth.get(r) ?? CARD_W;
    if (validRoots.length > 1 && rowCursorX > PAD_X && rowCursorX + rWidth > MAX_ROW_WIDTH) {
      rowCursorX = PAD_X;
      rowTopY = rowMaxBottom + ROW_GAP;
      rowMaxBottom = rowTopY;
    }
    const b = placeSubtree(r, rowCursorX, rowTopY, null, new Set([r]));
    if (b > rowMaxBottom) rowMaxBottom = b;
    if (b > globalMaxBottom) globalMaxBottom = b;
    rowCursorX += rWidth + ROOT_GAP;
    if (rowCursorX > maxRowRight) maxRowRight = rowCursorX;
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
    totalWidth: Math.max(560, Math.round(maxRowRight + PAD_X)),
    totalHeight: Math.max(380, Math.round(globalMaxBottom + PAD_Y + 16)),
  };
}
