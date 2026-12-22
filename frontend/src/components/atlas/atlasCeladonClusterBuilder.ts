import type { EdgeData, NodeData } from '@antv/g6';
import type {
  EntityType,
  OntologyBundle,
  PatchEntry,
  PropertyDef,
  UnifiedTermItem,
} from '../../types/ontology';
import {
  VIRTUAL_MODULE_PREFIX,
  projectForestToVisibleGraph,
  type HierarchyForest,
} from '../atlasHierarchyFolding';
import {
  ATLAS_FONT_SANS,
  YONGXIN_PALETTE,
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
 * Pure-inheritance organic Celadon cluster layout for Lens 3 (`实体类型`).
 * Zero cross-tree business edges enter the physics simulation so entities
 * naturally separate into untangled celadon sub-clusters with >= 25px circle clearance.
 */
const celadonLayoutCache = new WeakMap<
  EntityType[],
  {
    posById: Map<string, { x: number; y: number }>;
    bounds: { minX: number; maxX: number; minY: number; maxY: number };
  }
>();

export function getPureInheritanceCeladonLayout(
  entities: EntityType[],
  forest: HierarchyForest,
): {
  posById: Map<string, { x: number; y: number }>;
  bounds: { minX: number; maxX: number; minY: number; maxY: number };
} {
  if (entities.length > 0 && celadonLayoutCache.has(entities)) {
    return celadonLayoutCache.get(entities)!;
  }

  const posById = new Map<string, { x: number; y: number }>();
  const allIds: string[] = [];
  const edges: Array<{ s: string; t: string; idealLen: number }> = [];

  let seed = 0x51a7beef;
  const rand = (): number => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };

  const roots = forest.rootIds;
  const rootCount = Math.max(1, roots.length);

  roots.forEach((rootId, idx) => {
    const angle = (2 * Math.PI * idx) / rootCount - Math.PI / 2;
    const baseR = rootCount <= 5 ? 165 : 225;
    const rx = Math.cos(angle) * baseR;
    const ry = Math.sin(angle) * baseR * 0.84;
    posById.set(rootId, { x: rx, y: ry });
    allIds.push(rootId);

    const placeChildren = (parentId: string, baseAngle: number, depth: number): void => {
      const node = forest.nodesById.get(parentId);
      if (!node || node.childIds.length === 0) return;
      const pPos = posById.get(parentId)!;
      const count = node.childIds.length;
      const spread = depth === 1 ? Math.PI * 1.15 : Math.PI * 0.82;
      // Intra-cluster radius is what the inter-cluster clearance below has to pay for: a tighter blob
      // needs less reserved air, and the `minDist = 25` pass right after this one is the real floor, so
      // these spring targets only set how much slack a cluster keeps around that floor. Large clusters
      // are already density-bound and barely move; the small ones pull in, which is what removes the
      // envelope inflation the clearance pass used to add.
      const stepR = depth === 1 ? 62 : 43;

      node.childIds.forEach((cid, cIdx) => {
        const frac = count === 1 ? 0 : cIdx / (count - 1) - 0.5;
        const a = baseAngle + frac * spread + (rand() - 0.5) * 0.24;
        const r = stepR + (cIdx % 3) * 11;
        posById.set(cid, {
          x: pPos.x + Math.cos(a) * r,
          y: pPos.y + Math.sin(a) * r,
        });
        allIds.push(cid);
        edges.push({
          s: parentId,
          t: cid,
          idealLen:
            cid.startsWith(VIRTUAL_MODULE_PREFIX) ||
            parentId.startsWith(VIRTUAL_MODULE_PREFIX)
              ? 46
              : depth === 1
                ? 54
                : 38,
        });
        placeChildren(cid, a, depth + 1);
      });
    };

    placeChildren(rootId, angle, 1);
  });

  for (const e of entities) {
    if (!posById.has(e.code)) {
      const a = rand() * Math.PI * 2;
      posById.set(e.code, { x: Math.cos(a) * 180, y: Math.sin(a) * 150 });
      allIds.push(e.code);
    }
  }

  const n = allIds.length;
  const xs = new Float64Array(n);
  const ys = new Float64Array(n);
  const vx = new Float64Array(n);
  const vy = new Float64Array(n);
  const idxById = new Map<string, number>();
  allIds.forEach((id, i) => {
    idxById.set(id, i);
    const p = posById.get(id)!;
    xs[i] = p.x;
    ys[i] = p.y;
  });

  const edgePairs = edges
    .map((e) => ({
      si: idxById.get(e.s) ?? -1,
      ti: idxById.get(e.t) ?? -1,
      len: e.idealLen,
    }))
    .filter((e) => e.si >= 0 && e.ti >= 0);

  const steps = 240;
  for (let step = 0; step < steps; step += 1) {
    const alpha = (1 - step / steps) * 0.85;
    vx.fill(0);
    vy.fill(0);

    for (let i = 0; i < n; i += 1) {
      for (let j = i + 1; j < n; j += 1) {
        let dx = xs[j] - xs[i];
        let dy = ys[j] - ys[i];
        const d2 = dx * dx + dy * dy + 1;
        const d = Math.sqrt(d2);
        if (d > 420) continue;
        const rep = (1550 / d2) * alpha;
        dx /= d;
        dy /= d;
        vx[i] -= dx * rep;
        vy[i] -= dy * rep;
        vx[j] += dx * rep;
        vy[j] += dy * rep;
      }
    }

    for (const ep of edgePairs) {
      const dx = xs[ep.ti] - xs[ep.si];
      const dy = ys[ep.ti] - ys[ep.si];
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const force = (d - ep.len) * 0.09 * alpha;
      const fx = (dx / d) * force;
      const fy = (dy / d) * force;
      vx[ep.si] += fx;
      vy[ep.si] += fy;
      vx[ep.ti] -= fx;
      vy[ep.ti] -= fy;
    }

    for (let i = 0; i < n; i += 1) {
      vx[i] -= xs[i] * 0.009 * alpha;
      vy[i] -= ys[i] * 0.011 * alpha;
      xs[i] += Math.max(-16, Math.min(16, vx[i]));
      ys[i] += Math.max(-16, Math.min(16, vy[i]));
    }
  }

  let rawMinX = Infinity;
  let rawMaxX = -Infinity;
  let rawMinY = Infinity;
  let rawMaxY = -Infinity;
  for (let i = 0; i < n; i += 1) {
    if (xs[i] < rawMinX) rawMinX = xs[i];
    if (xs[i] > rawMaxX) rawMaxX = xs[i];
    if (ys[i] < rawMinY) rawMinY = ys[i];
    if (ys[i] > rawMaxY) rawMaxY = ys[i];
  }
  const spanX = Math.max(1, rawMaxX - rawMinX);
  const spanY = Math.max(1, rawMaxY - rawMinY);
  const cx = (rawMinX + rawMaxX) / 2;
  const cy = (rawMinY + rawMaxY) / 2;
  // World budget for the celadon view: the relaxed layout is scaled down (never up) to fit this envelope
  // before the `minDist` and clearance passes below, which then add only the air their own rules need.
  // This is the knob that sets what `fitGraphToBounds` actually sees: at the old 640x475 the 21-cluster
  // steel domain settled at 723x651 and lost 16% of the 适应画布 zoom on all three panes that reuse this
  // layout, while at 450x475 it lands at 656x546, i.e. the same zoom the view had before this feature.
  // Tuned against those panes: see docs/evidence/graph-cluster-repulsion/METRICS.md.
  const targetScale = Math.min(450 / spanX, 475 / spanY, 1.0);
  for (let i = 0; i < n; i += 1) {
    xs[i] = (xs[i] - cx) * targetScale;
    ys[i] = (ys[i] - cy) * targetScale;
  }

  const minDist = 25;
  for (let pass = 0; pass < 24; pass += 1) {
    let moved = false;
    for (let i = 0; i < n; i += 1) {
      for (let j = i + 1; j < n; j += 1) {
        const dx = xs[j] - xs[i];
        const dy = ys[j] - ys[i];
        const d = Math.hypot(dx, dy) || 0.01;
        if (d < minDist) {
          const push = (minDist - d) * 0.52;
          const ux = dx / d;
          const uy = dy / d;
          xs[i] -= ux * push;
          ys[i] -= uy * push;
          xs[j] += ux * push;
          ys[j] += uy * push;
          moved = true;
        }
      }
    }
    if (!moved) break;
  }

  // Adaptive L1 cluster clearance (`repulsion-scaled`): L1 centres start on a fixed ring, so a large
  // cluster is crowded by its neighbour as soon as both expand. This pass adds inter-cluster air on top
  // of the `minDist` pass above: whole root subtrees are pushed apart until every pair of nodes that
  // live in *different* clusters keeps `r_i + r_j + 6px`. Only rigid translation is used, so
  // intra-cluster shape stays intact and every fold preset keeps identical coordinates (zero drift).
  // Spacing follows the real node outline instead of a bounding circle, which keeps the world (and
  // therefore the fit zoom of all three reused panes) close to the un-cleared layout.
  if (roots.length > 1) {
    const clusterMemberIdx: number[][] = [];
    const clusterCentreIdx: number[] = [];
    for (const rootId of roots) {
      const centre = idxById.get(rootId);
      if (centre === undefined) continue;
      const members: number[] = [];
      const stack = [rootId];
      while (stack.length > 0) {
        const id = stack.pop()!;
        const mi = idxById.get(id);
        if (mi !== undefined) members.push(mi);
        for (const cid of forest.nodesById.get(id)?.childIds ?? []) stack.push(cid);
      }
      clusterMemberIdx.push(members);
      clusterCentreIdx.push(centre);
    }
    // Per-node *static* radius: half of the largest `size` buildAtlasCeladonEntityGraph can give that
    // node (36 selected, a transient highlight and not a layout state, / 30 virtual module, / 27
    // collapsed root, / 22 entity). Reading the per-preset size here would tie the master coordinates to
    // the fold preset and break zero drift, so each node reserves its own worst stable case.
    // The 36px selected state stays out: at the reserved distance it overflows a neighbour by up to 1px
    // of circle (its r18 against a 22px entity) or ~3px of its 4px selection stroke, and only one node
    // is selected at a time, so it is a transient highlight rather than a layout state (see METRICS).
    const nodeRadius = allIds.map((id) => {
      const node = forest.nodesById.get(id);
      if (node?.isVirtualModule) return 15;
      return (node?.childIds.length ?? 0) > 0 ? 13.5 : 11;
    });
    const maxNodeRadius = nodeRadius.reduce((m, r) => Math.max(m, r), 0);
    // The rule: two nodes in different clusters keep 6px of air on top of their own radii, so two
    // neighbouring clusters read as separate groups instead of one blob. Only the 6 is a spec constant
    // here, and `verify-atlas-g6-layout.mjs` asserts the same rule against the rendered `style.size`.
    // The guarantee holds on these unrounded coordinates; `posById` rounds to 0.1px, so the guard
    // tolerates 0.15px of quantisation instead of reporting a boundary case as a failure.
    const CROSS_CLUSTER_CLEARANCE = 6;

    // Bounding radius per cluster (max member distance from its centre). Translations are rigid, so this
    // is constant: it orders the insertion (biggest first) and prunes the fit test below.
    const clusterRadius = clusterMemberIdx.map((members, k) => {
      const centre = clusterCentreIdx[k];
      let r = 0;
      for (const mi of members) {
        r = Math.max(r, Math.hypot(xs[mi] - xs[centre], ys[mi] - ys[centre]));
      }
      return r;
    });

    // Deterministic insertion instead of relaxation: clusters are placed one by one, biggest first, at the
    // first free position found on an outward spiral around their ring seed. A placed cluster never moves
    // again, so the pass cannot oscillate, it keeps most clusters near the ring they started on, and it
    // ends with the spacing promise holding exactly (no random tie-breaking, no jitter).
    const order = [...clusterMemberIdx.keys()].sort(
      (a, b) => clusterRadius[b] - clusterRadius[a] || a - b,
    );
    const placedMembers: number[] = [];
    let placedReach = 0; // max |position| of any placed node, used to bound the spiral
    // 12px per ring: finer rings cost more `fits` calls without separating clusters any further, coarser
    // ones visibly quantise the clearance.
    const SPIRAL_STEP = 12;
    // Spiral on an ellipse: the ring seed already compresses y by 0.84 and the panes that reuse this
    // layout are landscape (main canvas 738x530, narrow column 385x320, release preview 1024x260,
    // measured at a 1440x900 viewport, see docs/evidence/graph-cluster-repulsion/METRICS.md), so a
    // rounder pack would only waste the shorter side and force 适应画布 to zoom out further.
    const SPIRAL_Y_SCALE = 0.8;
    // Cost: candidate positions x placed members x cluster members, i.e. quadratic in the node count in
    // the worst case. The spiral is bounded by `freeRadius`, and the real corpus tops out at 21 L1
    // clusters; the r2 review measured synthetic forests (200 clusters / 40 children, and 100x40) in
    // seconds. Nothing that size exists today, and a domain with hundreds of roots would want a grid
    // prune (PR #1 review r2, R6).
    for (const k of order) {
      const members = clusterMemberIdx[k];
      const centre = clusterCentreIdx[k];
      const cx = xs[centre];
      const cy = ys[centre];

      // A candidate offset is free when every node of this cluster keeps `r_i + r_j + 6px` from every
      // already placed node.
      const fits = (offsetX: number, offsetY: number): boolean => {
        for (const placed of placedMembers) {
          const bx = xs[placed];
          const by = ys[placed];
          const placedRadius = nodeRadius[placed];
          // Cheap reject: cluster members sit within `clusterRadius[k]` of the candidate centre, so past
          // that plus the largest possible pair of radii nothing can conflict any more.
          if (
            Math.hypot(bx - (cx + offsetX), by - (cy + offsetY)) >
            clusterRadius[k] + maxNodeRadius + placedRadius + CROSS_CLUSTER_CLEARANCE
          ) {
            continue;
          }
          for (const mi of members) {
            if (
              Math.hypot(xs[mi] + offsetX - bx, ys[mi] + offsetY - by) <
              nodeRadius[mi] + placedRadius + CROSS_CLUSTER_CLEARANCE
            ) {
              return false;
            }
          }
        }
        return true;
      };

      // Past this offset the candidate centre is further from every placed node than
      // `clusterRadius[k] + 2 * maxNodeRadius + 6px`, so the first candidate on that ring is free and
      // the spiral always terminates (`|offset| >= SPIRAL_Y_SCALE * radius`). A non-finite world is the
      // only input that cannot reach it, and is skipped instead of spinning forever.
      const reservedReach = clusterRadius[k] + 2 * maxNodeRadius + CROSS_CLUSTER_CLEARANCE;
      const freeRadius = (Math.hypot(cx, cy) + placedReach + reservedReach) / SPIRAL_Y_SCALE;
      if (!Number.isFinite(cx) || !Number.isFinite(freeRadius)) continue;
      let offsetX = 0;
      let offsetY = 0;
      for (let ring = 0; ; ring += 1) {
        const radius = ring * SPIRAL_STEP;
        // 48 samples is about 7.5 degrees apart at the largest radius; the cap keeps a far ring from
        // costing more `fits` calls than a near one.
        const samples = ring === 0 ? 1 : Math.min(48, 6 * ring);
        let found = false;
        for (let s = 0; s < samples && !found; s += 1) {
          // 0.7 rad per ring so successive rings do not sample aligned directions.
          const angle = (2 * Math.PI * s) / samples + ring * 0.7;
          const tryX = radius * Math.cos(angle);
          const tryY = radius * Math.sin(angle) * SPIRAL_Y_SCALE;
          if (fits(tryX, tryY)) {
            offsetX = tryX;
            offsetY = tryY;
            found = true;
          }
        }
        if (found || radius >= freeRadius) break;
      }

      // Ring 0 free (the usual case for a domain whose clusters do not touch) keeps the seed and moves
      // nothing.
      if (offsetX !== 0 || offsetY !== 0) {
        for (const mi of members) {
          xs[mi] += offsetX;
          ys[mi] += offsetY;
        }
      }
      for (const mi of members) {
        placedMembers.push(mi);
        placedReach = Math.max(placedReach, Math.hypot(xs[mi], ys[mi]));
      }
    }
  }

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (let i = 0; i < n; i += 1) {
    const x = Math.round(xs[i] * 10) / 10;
    const y = Math.round(ys[i] * 10) / 10;
    posById.set(allIds[i], { x, y });
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  }
  if (!Number.isFinite(minX)) {
    minX = -260;
    maxX = 260;
    minY = -200;
    maxY = 200;
  }

  const res = {
    posById,
    bounds: {
      minX: minX - 42,
      maxX: maxX + 42,
      minY: minY - 36,
      maxY: maxY + 36,
    },
  };
  if (entities.length > 0) {
    celadonLayoutCache.set(entities, res);
  }
  return res;
}

/**
 * Build Lens 3 (`实体类型`) G6 GraphData:
 * Pure-inheritance Celadon circles (`22px / 27px / 36px` + `4px #bf9d5c` gold selection ring)
 * with `L1 / L2 / 全量` zero-drift folding, optional cross-tree business relation arcs,
 * optional lavender property satellites, and red/green Diff badges.
 */
export function buildAtlasCeladonEntityGraph(params: {
  bundle: OntologyBundle | null;
  index: YongxinOntologyIndex;
  filteredEntities: Array<UnifiedTermItem & { kind: 'entity' }>;
  activeTerm: UnifiedTermItem | null;
  expandProperties: boolean;
  overlayRelations: boolean;
  showDeprecated: boolean;
  showAllLabels: boolean;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
  forest: HierarchyForest;
  collapsedIds: ReadonlySet<string>;
  draggedPositions?: ReadonlyMap<string, { x: number; y: number }>;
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
  } = params;

  const layout = getPureInheritanceCeladonLayout(index.entities, forest);
  const filteredEntityCodes = new Set(filteredEntities.map((e) => e.code));

  const projection = projectForestToVisibleGraph({
    forest,
    collapsedIds,
    allowedEntityCodes: filteredEntityCodes,
    relations: overlayRelations ? index.relations : [],
    showRollupEdges: overlayRelations,
  });

  const visibleEntries = projection.visibleNodes;
  const visibleSet = projection.visibleIdSet;

  const selectedEntityCode =
    activeTerm?.kind === 'entity' ? activeTerm.code : null;

  const spreadFactor = showAllLabels ? 1.35 : 1.0;
  const resolvePos = (id: string): { x: number; y: number } => {
    const dragged = draggedPositions?.get(id);
    if (dragged) return dragged;
    const base = layout.posById.get(id) ?? { x: 0, y: 0 };
    if (spreadFactor === 1.0) return base;
    return {
      x: Math.round(base.x * spreadFactor * 10) / 10,
      y: Math.round(base.y * spreadFactor * 10) / 10,
    };
  };

  type LabelPlacement = 'bottom' | 'top' | 'right' | 'left';
  interface LabelBoxCfg {
    placement: LabelPlacement;
    offsetX: number;
    offsetY: number;
  }
  const labelPlacementById = new Map<string, LabelBoxCfg>();
  const labelVisibleIds = new Set<string>();
  const placedBoxes: Array<{ x0: number; y0: number; x1: number; y1: number }> = [];
  const prioritized = [...visibleEntries].sort((a, b) => {
    if (a.node.id === selectedEntityCode) return -1;
    if (b.node.id === selectedEntityCode) return 1;
    const diffA = diffOpByCode.has(a.node.id) ? 1 : 0;
    const diffB = diffOpByCode.has(b.node.id) ? 1 : 0;
    if (diffA !== diffB) return diffB - diffA;
    const rootA = a.node.level <= 1 ? 1 : 0;
    const rootB = b.node.level <= 1 ? 1 : 0;
    if (rootA !== rootB) return rootB - rootA;
    const colA = a.isCollapsed ? 1 : 0;
    const colB = b.isCollapsed ? 1 : 0;
    if (colA !== colB) return colB - colA;
    return b.node.totalEntityDescendants - a.node.totalEntityDescendants;
  });

  if (showAllLabels) {
    const boxesOverlap = (
      a: { x0: number; y0: number; x1: number; y1: number },
      b: { x0: number; y0: number; x1: number; y1: number },
    ) => !(a.x1 + 2 < b.x0 || a.x0 > b.x1 + 2 || a.y1 + 2 < b.y0 || a.y0 > b.y1 + 2);
    const makeBox = (
      pos: { x: number; y: number },
      r: number,
      w: number,
      h: number,
      placement: LabelPlacement,
      offX: number,
      offY: number,
    ) => {
      if (placement === 'bottom') {
        return { x0: pos.x + offX - w / 2, y0: pos.y + r + offY, x1: pos.x + offX + w / 2, y1: pos.y + r + offY + h };
      }
      if (placement === 'top') {
        return { x0: pos.x + offX - w / 2, y0: pos.y - r - offY - h, x1: pos.x + offX + w / 2, y1: pos.y - r - offY };
      }
      if (placement === 'right') {
        return { x0: pos.x + r + offX, y0: pos.y + offY - h / 2, x1: pos.x + r + offX + w, y1: pos.y + offY + h / 2 };
      }
      return { x0: pos.x - r - offX - w, y0: pos.y + offY - h / 2, x1: pos.x - r - offX, y1: pos.y + offY + h / 2 };
    };
    const candidates: LabelBoxCfg[] = [
      { placement: 'bottom', offsetX: 0, offsetY: 4 },
      { placement: 'top', offsetX: 0, offsetY: 4 },
      { placement: 'right', offsetX: 5, offsetY: 0 },
      { placement: 'left', offsetX: 5, offsetY: 0 },
      { placement: 'bottom', offsetX: 0, offsetY: 22 },
      { placement: 'top', offsetX: 0, offsetY: 22 },
      { placement: 'right', offsetX: 8, offsetY: 18 },
      { placement: 'left', offsetX: 8, offsetY: 18 },
      { placement: 'right', offsetX: 8, offsetY: -18 },
      { placement: 'left', offsetX: 8, offsetY: -18 },
      { placement: 'bottom', offsetX: 0, offsetY: 40 },
      { placement: 'top', offsetX: 0, offsetY: 40 },
    ];
    for (const entry of prioritized) {
      const fNode = entry.node;
      const pos = resolvePos(fNode.id);
      const isSel = fNode.id === selectedEntityCode;
      const hiddenCount = entry.hiddenEntityCount;
      const label = hiddenCount > 0 ? `${fNode.name} (+${hiddenCount})` : fNode.name;
      const w = estimateTextWidth(truncateText(label, 14), isSel ? 13 : 11.5) + 8;
      const h = 16;
      const r = isSel ? 18 : hiddenCount > 0 ? 13.5 : 11;
      let chosen = candidates[0];
      let chosenBox = makeBox(pos, r, w, h, chosen.placement, chosen.offsetX, chosen.offsetY);
      for (const cand of candidates) {
        const box = makeBox(pos, r, w, h, cand.placement, cand.offsetX, cand.offsetY);
        if (!placedBoxes.some((b) => boxesOverlap(box, b))) {
          chosen = cand;
          chosenBox = box;
          break;
        }
      }
      labelPlacementById.set(fNode.id, chosen);
      labelVisibleIds.add(fNode.id);
      placedBoxes.push(chosenBox);
    }
  } else {
    for (const entry of prioritized) {
      const fNode = entry.node;
      const pos = resolvePos(fNode.id);
      const isSel = fNode.id === selectedEntityCode;
      const isDiff = diffOpByCode.has(fNode.id);
      const hiddenCount = entry.hiddenEntityCount;
      const label = hiddenCount > 0 ? `${fNode.name} (+${hiddenCount})` : fNode.name;
      const w = estimateTextWidth(truncateText(label, 14), isSel ? 13 : 11.5) + 6;
      const h = 16;
      const r = isSel ? 18 : hiddenCount > 0 ? 13.5 : 11;
      const box = {
        x0: pos.x - w / 2,
        y0: pos.y + r + 2,
        x1: pos.x + w / 2,
        y1: pos.y + r + 2 + h,
      };
      const overlaps = placedBoxes.some(
        (b) => !(box.x1 < b.x0 || box.x0 > b.x1 || box.y1 < b.y0 || box.y0 > b.y1),
      );
      if (isSel || isDiff || !overlaps) {
        labelVisibleIds.add(fNode.id);
        placedBoxes.push(box);
      }
    }
  }

  const nodes: NodeData[] = [];
  const edges: EdgeData[] = [];
  const nodeMetaById = new Map<string, AtlasG6NodeMeta>();
  const edgeMetaById = new Map<string, AtlasG6EdgeMeta>();

  let propertyNodeCount = 0;

  for (const entry of visibleEntries) {
    const fNode = entry.node;
    const id = fNode.id;
    const pos = resolvePos(id);
    const isSelected = id === selectedEntityCode;
    const diffOp = diffOpByCode.get(id);
    const hiddenCount = entry.hiddenEntityCount;
    const hasFoldable = fNode.childIds.length > 0;
    const isCollapsed = entry.isCollapsed;
    const showLabel = labelVisibleIds.has(id);
    const lblCfg = labelPlacementById.get(id);

    const size = isSelected
      ? 36
      : fNode.isVirtualModule
        ? 30
        : isCollapsed && hiddenCount > 0
          ? 27
          : 22;

    const labelStr =
      isCollapsed && hiddenCount > 0
        ? `${truncateText(fNode.name, 12)} (+${hiddenCount})`
        : truncateText(fNode.name, 13);

    nodeMetaById.set(id, {
      id,
      code: id,
      name: fNode.name,
      kind: fNode.isVirtualModule ? 'virtual_module' : 'entity',
      module: fNode.module,
      isVirtualModule: fNode.isVirtualModule,
      hasFoldableChildren: hasFoldable,
      isCollapsed,
      hiddenDescendantCount: hiddenCount,
      diffOp,
    });

    nodes.push({
      id,
      type: 'circle',
      states: [],
      style: {
        x: pos.x,
        y: pos.y,
        size,
        fill: fNode.isVirtualModule
          ? YONGXIN_PALETTE.accent
          : diffFillForOp(diffOp, YONGXIN_PALETTE.entity),
        stroke: isSelected
          ? YONGXIN_PALETTE.selectedGold
          : diffOp
            ? '#fffdf7'
            : isCollapsed && hiddenCount > 0
              ? YONGXIN_PALETTE.accent
              : YONGXIN_PALETTE.entityBorder,
        lineWidth: isSelected ? 4 : isCollapsed && hiddenCount > 0 ? 2.4 : 1.8,
        shadowColor: isSelected
          ? 'rgba(191, 157, 92, 0.36)'
          : 'rgba(54, 45, 32, 0.08)',
        shadowBlur: isSelected ? 14 : 5,
        cursor: 'pointer',
        zIndex: isSelected ? 30 : isCollapsed ? 18 : 10,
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
          ? '#1d3c38'
          : diffOp
            ? diffStrokeForOp(diffOp, YONGXIN_PALETTE.ink)
            : YONGXIN_PALETTE.ink,
        labelFontSize: isSelected ? 13 : 11.5,
        labelFontWeight: isSelected || isCollapsed || Boolean(diffOp) ? 700 : 500,
        labelFontFamily: ATLAS_FONT_SANS,
        labelBackground: showLabel,
        labelBackgroundFill: YONGXIN_PALETTE.labelBackdrop,
        labelBackgroundRadius: 5,
        labelPadding: [1, 5],
        badges: diffBadgeForOp(diffOp),
        badgeFontSize: 9,
        badgePadding: [1, 4],
      },
    });
  }

  for (const link of projection.structuralLinks) {
    if (!visibleSet.has(link.sourceId) || !visibleSet.has(link.targetId)) continue;
    const edgeId = `inh::${link.key}`;
    edgeMetaById.set(edgeId, {
      id: edgeId,
      source: link.sourceId,
      target: link.targetId,
      label: link.isVirtualModuleLink ? '模块分组 → 根实体' : '上位类 → 子类',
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
        stroke: YONGXIN_PALETTE.inheritEdge,
        lineWidth: 1.2,
        lineDash: link.isVirtualModuleLink ? [4, 3] : undefined,
        strokeOpacity: 0.76,
        curveOffset: 8,
        endArrow: true,
        endArrowSize: 5,
        endArrowType: 'vee',
        zIndex: 3,
      },
    });
  }

  if (overlayRelations) {
    for (const d of projection.directRelationEdges) {
      if (!visibleSet.has(d.sourceCode) || !visibleSet.has(d.targetCode)) continue;
      if (d.sourceCode === d.targetCode) continue;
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
          stroke: YONGXIN_PALETTE.copperEdge,
          lineWidth: 1.35,
          strokeOpacity: 0.56,
          curveOffset: 22,
          endArrow: true,
          endArrowSize: 5.5,
          endArrowType: 'vee',
          zIndex: 4,
        },
      });
    }

    for (const r of projection.rolledUpEdges) {
      if (!visibleSet.has(r.sourceId) || !visibleSet.has(r.targetId)) continue;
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
          stroke: YONGXIN_PALETTE.copperEdge,
          lineWidth: Math.min(2.6, 1.35 + Math.log2(r.count + 1) * 0.4),
          lineDash: [5, 4],
          strokeOpacity: 0.64,
          curveOffset: 28,
          endArrow: true,
          endArrowSize: 6,
          endArrowType: 'vee',
          labelText: r.count > 1 ? `×${r.count}` : '',
          labelFontSize: 10,
          labelFill: '#69452c',
          labelBackground: r.count > 1,
          labelBackgroundFill: YONGXIN_PALETTE.pillBackdrop,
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
        (dom) => visibleSet.has(dom) && !dom.startsWith(VIRTUAL_MODULE_PREFIX),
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
            stroke: YONGXIN_PALETTE.attribute,
            lineWidth: 1,
            lineDash: [3, 3],
            strokeOpacity: 0.62,
            zIndex: 2,
          },
        });
      }
    }

    propertyNodeCount = includedProps.size;

    for (const [ownerCode, props] of propAttachments.entries()) {
      const ownerPos = resolvePos(ownerCode);
      props.forEach((p, idx) => {
        const angle = (2 * Math.PI * idx) / Math.max(1, props.length) - Math.PI / 3;
        const dist = 26 + (idx % 2) * 9;
        const px = Math.round((ownerPos.x + Math.cos(angle) * dist) * 10) / 10;
        const py = Math.round((ownerPos.y + Math.sin(angle) * dist) * 10) / 10;
        const isSel = activeTerm?.code === p.code;
        const diffOp = diffOpByCode.get(p.code);

        nodeMetaById.set(p.code, {
          id: p.code,
          code: p.code,
          name: p.name,
          kind: 'attribute',
          module: p.module ?? '',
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
            size: isSel ? 18 : 11,
            fill: diffFillForOp(diffOp, YONGXIN_PALETTE.attribute),
            stroke: isSel ? YONGXIN_PALETTE.selectedGold : YONGXIN_PALETTE.entityBorder,
            lineWidth: isSel ? 3 : 1.4,
            cursor: 'pointer',
            zIndex: isSel ? 28 : 8,
            labelText: isSel || showAllLabels ? truncateText(p.name, 10) : '',
            labelPlacement: 'bottom',
            labelOffsetY: 2,
            labelFill: YONGXIN_PALETTE.inkSoft,
            labelFontSize: 10.5,
            labelFontFamily: ATLAS_FONT_SANS,
            labelBackground: isSel || showAllLabels,
            labelBackgroundFill: YONGXIN_PALETTE.labelBackdrop,
            labelBackgroundRadius: 4,
            labelPadding: [1, 4],
          },
        });
      });
    }
  }

  const totalPool = filteredEntities.length;
  const visibleRealEntityCount = projection.visibleRealEntityCount;
  const virtualModCount = visibleEntries.filter((e) => e.node.isVirtualModule).length;
  const hiddenCount = projection.hiddenRealEntityCount;
  const propClause = propertyNodeCount > 0 ? ` + ${propertyNodeCount} 属性` : '';
  const foldClause = hiddenCount > 0 ? `（已收起 ${hiddenCount} 个下层实体）` : '';

  const summaryText =
    visibleRealEntityCount === 0 && virtualModCount > 0
      ? `实体类型 · ${virtualModCount} 个模块簇（已收起 ${hiddenCount} / ${totalPool} 实体，双击模块原地散开）`
      : `实体类型 · ${visibleRealEntityCount} / ${totalPool} 实体${propClause}（${edges.length} 连线）${foldClause}`;

  return {
    mode: 'entity',
    data: { nodes, edges },
    focusCode: selectedEntityCode,
    focusTermName: activeTerm?.name ?? '',
    entityNodeCount: visibleRealEntityCount,
    hiddenEntityCount: hiddenCount,
    propertyNodeCount,
    totalEntityPoolCount: totalPool,
    edgeCount: edges.length,
    summaryText,
    masterBounds:
      spreadFactor === 1.0
        ? layout.bounds
        : {
            minX: layout.bounds.minX * spreadFactor,
            maxX: layout.bounds.maxX * spreadFactor,
            minY: layout.bounds.minY * spreadFactor,
            maxY: layout.bounds.maxY * spreadFactor,
          },
    nodeMetaById,
    edgeMetaById,
  };
}
