import type { AtlasStandardRelation } from '../../panorama/ontologyAtlasV1Model';

export type PanoramaEdgeRelation = Pick<AtlasStandardRelation, 'from' | 'to' | 'label' | 'colorVar' | 'markerId'>;

export interface ComputedSvgEdge {
  key: string;
  rel: PanoramaEdgeRelation;
  d: string;
  lx: number;
  ly: number;
  pillWidth: number;
}

interface BoxRect {
  left: number;
  right: number;
  top: number;
  bottom: number;
  cx: number;
  cy: number;
}

interface PlainRect {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

function getRelativeBox(el: Element, rootRect: DOMRect): BoxRect {
  const r = el.getBoundingClientRect();
  return {
    left: r.left - rootRect.left,
    right: r.right - rootRect.left,
    top: r.top - rootRect.top,
    bottom: r.bottom - rootRect.top,
    cx: r.left - rootRect.left + r.width / 2,
    cy: r.top - rootRect.top + r.height / 2,
  };
}

function evalBezier(
  t: number,
  x1: number,
  y1: number,
  cx1: number,
  cy1: number,
  cx2: number,
  cy2: number,
  x2: number,
  y2: number,
) {
  const mt = 1 - t;
  return {
    x: mt * mt * mt * x1 + 3 * mt * mt * t * cx1 + 3 * mt * t * t * cx2 + t * t * t * x2,
    y: mt * mt * mt * y1 + 3 * mt * mt * t * cy1 + 3 * mt * t * t * cy2 + t * t * t * y2,
  };
}

function overlapsAny(box: PlainRect, obstacles: PlainRect[]): boolean {
  return obstacles.some(
    (ob) =>
      box.left < ob.right &&
      box.right > ob.left &&
      box.top < ob.bottom &&
      box.bottom > ob.top,
  );
}

export function computePanoramaSvgEdges(
  canvasEl: HTMLDivElement,
  activeRelations: PanoramaEdgeRelation[],
  getNodeSelector: (id: string) => string = (id) => `[data-std-entity="${id}"]`,
): { width: number; height: number; edges: ComputedSvgEdge[] } {
  const rootRect = canvasEl.getBoundingClientRect();
  if (rootRect.width <= 0 || rootRect.height <= 0) {
    return { width: 0, height: 0, edges: [] };
  }

  const getRects = (selector: string, pad: number): PlainRect[] =>
    Array.from(canvasEl.querySelectorAll(selector)).map((el) => {
      const r = el.getBoundingClientRect();
      return {
        left: r.left - rootRect.left - pad,
        right: r.right - rootRect.left + pad,
        top: r.top - rootRect.top - pad,
        bottom: r.bottom - rootRect.top + pad,
      };
    });

  const fullObstacles = [
    ...getRects('[data-std-entity]', 3),
    ...getRects('.pano-blank-zone', 3),
    ...getRects('.pano-module-head', 3),
    ...getRects('.pano-band-head', 3),
    ...getRects('.pano-ortho-pill', 3),
  ];
  const placedPills: PlainRect[] = [];
  const epRow = canvasEl.querySelector('.pano-row-epistemic');
  const epCols = epRow
    ? getComputedStyle(epRow).gridTemplateColumns.trim().split(/\s+/).filter(Boolean).length
    : 1;
  const isNarrowSingleCol = epCols <= 1 || rootRect.width <= 780;
  const blankBoxes = getRects('.pano-blank-zone', 0);

  const computed: ComputedSvgEdge[] = [];
  activeRelations.forEach((rel, idx) => {
    const fromEl = canvasEl.querySelector(getNodeSelector(rel.from));
    const toEl = canvasEl.querySelector(getNodeSelector(rel.to));
    if (!fromEl || !toEl) return;

    const a = getRelativeBox(fromEl, rootRect);
    const b = getRelativeBox(toEl, rootRect);
    const dx = b.cx - a.cx;
    const dy = b.cy - a.cy;
    const isModuleEdge = /^M\d+$/.test(rel.from) && /^M\d+$/.test(rel.to);
    const isSameModuleRow = isModuleEdge && Math.abs(dy) < 28;
    let pathD: string | undefined;
    let routeChannelY: number | undefined;

    let x1: number;
    let y1: number;
    let x2: number;
    let y2: number;
    let cx1: number;
    let cy1: number;
    let cx2: number;
    let cy2: number;

    if (isModuleEdge && isSameModuleRow) {
      // Top-level process relations use a centered horizontal channel between cards.
      x1 = dx >= 0 ? a.right + 1 : a.left - 1;
      y1 = a.cy;
      x2 = dx >= 0 ? b.left - 3 : b.right + 3;
      y2 = b.cy;
      cx1 = x1 + (x2 - x1) / 3;
      cy1 = y1;
      cx2 = x1 + ((x2 - x1) * 2) / 3;
      cy2 = y2;
    } else if (isModuleEdge) {
      // The M3 → M6 bridge is a clean orthogonal route through the row gutter.
      const betweenBottoms = dy >= 0
        ? getRects('.pano-module-box', 0)
            .filter((box) => box.top >= a.top - 4 && box.bottom <= b.top + 4)
            .reduce((maxBottom, box) => Math.max(maxBottom, box.bottom), a.bottom)
        : a.top;
      const channelY = dy >= 0
        ? Math.min(b.top - 14, Math.max(a.bottom + 14, betweenBottoms + 14))
        : Math.max(b.bottom + 14, Math.min(a.top - 14, betweenBottoms - 14));
      x1 = a.cx;
      y1 = dy >= 0 ? a.bottom + 1 : a.top - 1;
      x2 = b.cx;
      y2 = dy >= 0 ? b.top - 3 : b.bottom + 3;
      routeChannelY = channelY;
      pathD = `M ${x1} ${y1} L ${x1} ${channelY} L ${x2} ${channelY} L ${x2} ${y2}`;
      cx1 = x1;
      cy1 = channelY;
      cx2 = x2;
      cy2 = channelY;
    } else if (isNarrowSingleCol && Math.abs(dx) < 60) {
      if (Math.abs(dy) <= 130) {
        x1 = a.cx;
        y1 = dy > 0 ? a.bottom + 1 : a.top - 1;
        x2 = b.cx;
        y2 = dy > 0 ? b.top - 3 : b.bottom + 3;
        const bend = (idx % 2 === 0 ? 1 : -1) * 16;
        cx1 = x1 + bend;
        cy1 = (y1 + y2) / 2;
        cx2 = x2 + bend;
        cy2 = (y1 + y2) / 2;
      } else {
        const side = idx % 2 === 0 ? 1 : -1;
        const gutterX =
          side > 0
            ? Math.min(rootRect.width - 8, Math.max(a.right, b.right) + 10)
            : Math.max(8, Math.min(a.left, b.left) - 10);
        x1 = side > 0 ? a.right - 2 : a.left + 2;
        y1 = a.cy;
        x2 = side > 0 ? b.right - 2 : b.left + 2;
        y2 = b.cy;
        cx1 = gutterX;
        cy1 = y1 + (dy > 0 ? 18 : -18);
        cx2 = gutterX;
        cy2 = y2 + (dy > 0 ? -18 : 18);
      }
    } else if (Math.abs(dy) > 140) {
      const blockingBlank =
        dy < 0
          ? blankBoxes.find(
              (bl) =>
                bl.top >= b.bottom - 6 &&
                bl.top - b.bottom < 120 &&
                bl.left < b.right &&
                bl.right > b.left &&
                a.top > bl.bottom,
            )
          : undefined;
      if (blockingBlank) {
        const useRight = a.cx >= b.cx;
        const bypassX = useRight
          ? Math.min(rootRect.width - 8, Math.max(b.right, blockingBlank.right) + 14)
          : Math.max(8, Math.min(b.left, blockingBlank.left) - 14);
        x1 = useRight ? a.right + 1 : a.left - 1;
        y1 = a.cy;
        x2 = useRight ? b.right + 3 : b.left - 3;
        y2 = b.cy;
        cx1 = bypassX;
        cy1 = y1 + (y2 - y1) * 0.25;
        cx2 = bypassX;
        cy2 = y2 + (y1 - y2) * 0.2;
      } else {
        x1 = a.cx;
        y1 = dy < 0 ? a.top - 1 : a.bottom + 1;
        x2 = b.cx;
        y2 = dy < 0 ? b.bottom + 3 : b.top - 3;
        const curveY = Math.abs(y2 - y1) * 0.45;
        cx1 = x1 + (dx > 0 ? 25 : -25);
        cy1 = dy < 0 ? y1 - curveY : y1 + curveY;
        cx2 = x2;
        cy2 = dy < 0 ? y2 + curveY : y2 - curveY;
      }
    } else if (Math.abs(dx) > Math.abs(dy) * 1.1) {
      // Top-level module relations stay on a straight horizontal channel above
      // the cards. The cards are intentionally wider than the old 240px limit,
      // so row membership is determined by the y alignment alone.
      const sameModRow = Math.abs(dy) < 20;
      if (dx > 0) {
        x1 = a.right + 1;
        y1 = sameModRow ? a.top + (a.bottom - a.top) * 0.35 : a.cy;
        x2 = b.left - 3;
        y2 = sameModRow ? b.top + (b.bottom - b.top) * 0.35 : b.cy;
      } else {
        x1 = a.left - 1;
        y1 = sameModRow ? a.top + (a.bottom - a.top) * 0.35 : a.cy;
        x2 = b.right + 3;
        y2 = sameModRow ? b.top + (b.bottom - b.top) * 0.35 : b.cy;
      }
      const span = Math.max(Math.abs(x2 - x1) * 0.42, 26);
      const arch = sameModRow ? -58 : ((idx % 3) - 1) * 18;
      cx1 = dx > 0 ? x1 + span : x1 - span;
      cy1 = y1 + arch;
      cx2 = dx > 0 ? x2 - span : x2 + span;
      cy2 = y2 + arch;
    } else if (Math.abs(dx) < 25 && Math.abs(dy) > 95) {
      x1 = a.right + 1;
      y1 = a.cy;
      x2 = b.right + 3;
      y2 = b.cy;
      const bulge = 26;
      cx1 = x1 + bulge;
      cy1 = y1 + (dy < 0 ? -12 : 12);
      cx2 = x2 + bulge;
      cy2 = y2 + (dy < 0 ? 12 : -12);
    } else {
      x1 = a.cx;
      y1 = dy > 0 ? a.bottom + 1 : a.top - 1;
      x2 = b.cx;
      y2 = dy > 0 ? b.top - 3 : b.bottom + 3;
      const bend = (idx % 2 === 0 ? 1 : -1) * 20;
      cx1 = x1 + bend;
      cy1 = (y1 + y2) / 2;
      cx2 = x2 + bend;
      cy2 = (y1 + y2) / 2;
    }

    const pillWidth = Math.max(rel.label.length * 5.6 + 14, 52);
    const pillH = 16;
    const mid = evalBezier(0.5, x1, y1, cx1, cy1, cx2, cy2, x2, y2);
    const curvePts: Array<{ x: number; y: number }> = [];
    for (let step = 0; step < 15; step += 1) {
      curvePts.push(evalBezier(0.08 + step * 0.06, x1, y1, cx1, cy1, cx2, cy2, x2, y2));
    }

    const minDistToCurve = (pt: { x: number; y: number }) => {
      let best = Infinity;
      for (const cp of curvePts) {
        const dist = Math.hypot(pt.x - cp.x, pt.y - cp.y);
        if (dist < best) best = dist;
      }
      return best;
    };

    const clampBox = (pt: { x: number; y: number }) => {
      const clampedX = Math.min(
        Math.max(pt.x, pillWidth / 2 + 4),
        Math.max(pillWidth / 2 + 4, rootRect.width - pillWidth / 2 - 4),
      );
      const clampedY = Math.min(
        Math.max(pt.y, pillH / 2 + 4),
        Math.max(pillH / 2 + 4, rootRect.height - pillH / 2 - 4),
      );
      return {
        x: clampedX,
        y: clampedY,
        box: {
          left: clampedX - pillWidth / 2,
          right: clampedX + pillWidth / 2,
          top: clampedY - pillH / 2,
          bottom: clampedY + pillH / 2,
        },
      };
    };

    const buildRingCandidates = (oyList: readonly number[], oxList: readonly number[]) => {
      const list: Array<{ x: number; y: number; score: number }> = [
        { x: a.cx, y: a.top - 15, score: 0 },
        { x: a.cx, y: a.bottom + 15, score: 0 },
        { x: b.cx, y: b.top - 15, score: 0 },
        { x: b.cx, y: b.bottom + 15, score: 0 },
      ];
      if (b.top - a.bottom >= 20) {
        list.push({ x: (a.cx + b.cx) / 2, y: (a.bottom + b.top) / 2, score: 0 });
      }
      if (a.top - b.bottom >= 20) {
        list.push({ x: (a.cx + b.cx) / 2, y: (b.bottom + a.top) / 2, score: 0 });
      }
      for (const c of list) {
        c.score = minDistToCurve(c) * 1.6 + Math.hypot(c.x - mid.x, c.y - mid.y) * 0.35;
      }
      for (const pt of curvePts) {
        for (const oy of oyList) {
          for (const ox of oxList) {
            const candPt = { x: pt.x + ox, y: pt.y + oy };
            list.push({
              x: candPt.x,
              y: candPt.y,
              score:
                minDistToCurve(candPt) * 1.6 +
                Math.hypot(candPt.x - mid.x, candPt.y - mid.y) * 0.35,
            });
          }
        }
      }
      list.sort((p, q) => p.score - q.score);
      return list;
    };

    let chosen = clampBox(mid);
    let placed = false;
    const primary = buildRingCandidates(
      [0, -14, 14, -22, 22, -30, 30, -38, 38, -48, 48, -60, 60, -74, 74],
      [0, -16, 16, -34, 34, -54, 54, -76, 76],
    );
    for (const cand of primary) {
      const c = clampBox(cand);
      if (!overlapsAny(c.box, fullObstacles) && !overlapsAny(c.box, placedPills)) {
        chosen = c;
        placed = true;
        break;
      }
    }
    if (!placed) {
      const wide = buildRingCandidates(
        [-140, -120, -100, -86, -68, -50, -32, -16, 0, 16, 32, 50, 68, 86, 100, 120, 140],
        [-140, -110, -84, -60, -36, -16, 0, 16, 36, 60, 84, 110, 140],
      );
      for (const cand of wide) {
        const c = clampBox(cand);
        if (!overlapsAny(c.box, fullObstacles) && !overlapsAny(c.box, placedPills)) {
          chosen = c;
          placed = true;
          break;
        }
      }
    }
    if (!placed) {
      const basePoints = [mid, ...curvePts];
      outer: for (let radiusY = 4; radiusY <= 360; radiusY += 4) {
        for (const signY of [-1, 1]) {
          for (const bp of basePoints) {
            const cx = isNarrowSingleCol ? rootRect.width / 2 : bp.x;
            const c = clampBox({ x: cx, y: bp.y + signY * radiusY });
            if (!overlapsAny(c.box, fullObstacles) && !overlapsAny(c.box, placedPills)) {
              chosen = c;
              placed = true;
              break outer;
            }
          }
        }
      }
    }
    if (isModuleEdge) {
      const labelY = isSameModuleRow ? a.top - 12 : (routeChannelY ?? (a.bottom + b.top) / 2) - 10;
      chosen = clampBox({ x: isSameModuleRow ? (x1 + x2) / 2 : (a.cx + b.cx) / 2, y: labelY });
    }

    placedPills.push({
      left: chosen.box.left - 3,
      right: chosen.box.right + 3,
      top: chosen.box.top - 3,
      bottom: chosen.box.bottom + 3,
    });

    computed.push({
      key: `${rel.from}-${rel.label}-${rel.to}-${idx}`,
      rel,
      d: pathD ?? `M ${x1} ${y1} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${x2} ${y2}`,
      lx: chosen.x,
      ly: chosen.y,
      pillWidth,
    });
  });

  return { width: rootRect.width, height: rootRect.height, edges: computed };
}
