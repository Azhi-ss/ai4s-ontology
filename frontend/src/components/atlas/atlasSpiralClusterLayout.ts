import {
  ATLAS_V1_MODULES,
  ATLAS_V1_MODULE_MAP,
  type AtlasDomainRow,
  type AtlasModuleId,
} from '../../types/ontology';
import {
  VIRTUAL_MODULE_PREFIX,
  type ForestNode,
  type HierarchyForest,
} from '../atlasHierarchyFolding';
import { inferAtlasModuleForTerm } from './atlasTreeRowsHelper';

export interface SpiralBounds {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

export interface SpiralNodePlacement {
  id: string;
  x: number;
  y: number;
  partitionId: AtlasModuleId;
  domain: AtlasDomainRow;
  tier: 0 | 1 | 2;
  angleFromCore: number;
  spin: 1 | -1;
  clusterCenterX: number;
  clusterCenterY: number;
}

export interface SpiralPartitionLayoutResult {
  placements: Map<string, SpiralNodePlacement>;
  clusterBoundsByNodeId: Map<string, SpiralBounds>;
  masterBounds: SpiralBounds;
  partitionIdByNodeId: Map<string, AtlasModuleId>;
}

const ONTIC_ORDER: readonly AtlasModuleId[] = ['M1', 'M2', 'M3', 'M4', 'M5'];
const EPISTEMIC_ORDER: readonly AtlasModuleId[] = ['M6', 'M7', 'M8'];
const CANONICAL_INDEX = new Map<AtlasModuleId, number>(
  ATLAS_V1_MODULES.map((m, idx) => [m.id, idx]),
);

const SWIRL_STRENGTH = 0.62;

function resolvePartitionId(
  node: ForestNode,
  termToPrimary?: ReadonlyMap<string, AtlasModuleId>,
): AtlasModuleId {
  if (!node.isVirtualModule && node.code && termToPrimary?.has(node.code)) {
    return termToPrimary.get(node.code)!;
  }
  const rawMod = node.isVirtualModule
    ? node.id.slice(VIRTUAL_MODULE_PREFIX.length)
    : node.module;
  const leading = /^\s*(M[1-8])\b/i.exec(rawMod || '');
  if (leading) {
    return leading[1].toUpperCase() as AtlasModuleId;
  }
  for (const mod of ATLAS_V1_MODULES) {
    if (rawMod === mod.name || node.name === mod.name) {
      return mod.id;
    }
  }
  return inferAtlasModuleForTerm(rawMod, node.name) ?? 'M1';
}

interface PartitionBucket {
  id: AtlasModuleId;
  domain: AtlasDomainRow;
  spin: 1 | -1;
  phase0: number;
  coreNode: ForestNode | null;
  realNodes: ForestNode[];
  estimatedRadius: number;
}

function estimateClusterRadius(realCount: number, radiusScale: number): number {
  if (realCount <= 0) return 54 * radiusScale;
  if (realCount <= 4) return 86 * radiusScale;
  if (realCount <= 12) return 120 * radiusScale;
  if (realCount <= 22) return 154 * radiusScale;
  if (realCount <= 35) return 188 * radiusScale;
  return 216 * radiusScale;
}

/**
 * Compute steady 360-degree logarithmic spiral partition layout for all visible nodes.
 * - Top row: Ontic 5 partitions (成分与配方 / 制备与工艺 / 多尺度结构 / 本征性能 / 服役表现)
 * - Bottom row: Epistemic 3 partitions (工具与手段 / 认知活动 / 观测数据)
 * - Adapts seamlessly to 1..8 non-empty partitions with zero dead whitespace.
 * - Cross-partition edges NEVER enter geometry so nodes stay symmetrically anchored around
 *   their own partition core.
 */
export function computeSpiralPartitionLayout(params: {
  visibleEntries: ReadonlyArray<{
    node: ForestNode;
    isCollapsed: boolean;
    hiddenEntityCount: number;
    hiddenDirectChildCount?: number;
  }>;
  forest: HierarchyForest;
  termToPrimary?: ReadonlyMap<string, AtlasModuleId>;
  showAllLabels: boolean;
  draggedPositions?: ReadonlyMap<string, { x: number; y: number }>;
}): SpiralPartitionLayoutResult {
  const { visibleEntries, termToPrimary, showAllLabels, draggedPositions } = params;

  const radiusScale = showAllLabels ? 1.28 : 1.0;
  const gapScale = showAllLabels ? 1.24 : 1.0;

  const buckets = new Map<AtlasModuleId, PartitionBucket>();
  const partitionIdByNodeId = new Map<string, AtlasModuleId>();

  const getOrCreateBucket = (pid: AtlasModuleId): PartitionBucket => {
    const existing = buckets.get(pid);
    if (existing) return existing;
    const idx = CANONICAL_INDEX.get(pid) ?? 0;
    const meta = ATLAS_V1_MODULE_MAP[pid];
    const bucket: PartitionBucket = {
      id: pid,
      domain: meta.domain,
      spin: idx % 2 === 0 ? 1 : -1,
      phase0: -Math.PI / 2 + idx * 0.48,
      coreNode: null,
      realNodes: [],
      estimatedRadius: 72 * radiusScale,
    };
    buckets.set(pid, bucket);
    return bucket;
  };

  for (const entry of visibleEntries) {
    const pid = resolvePartitionId(entry.node, termToPrimary);
    partitionIdByNodeId.set(entry.node.id, pid);
    const bucket = getOrCreateBucket(pid);
    if (entry.node.isVirtualModule) {
      if (!bucket.coreNode) {
        bucket.coreNode = entry.node;
      } else {
        // Defense-in-depth: never drop an extra virtual node silently
        bucket.realNodes.push(entry.node);
      }
    } else {
      bucket.realNodes.push(entry.node);
    }
  }

  for (const b of buckets.values()) {
    b.estimatedRadius = estimateClusterRadius(b.realNodes.length, radiusScale);
  }

  const activeOntic = ONTIC_ORDER.map((id) => buckets.get(id)).filter(
    (b): b is PartitionBucket => Boolean(b && (b.coreNode || b.realNodes.length > 0)),
  );
  const activeEpistemic = EPISTEMIC_ORDER.map((id) => buckets.get(id)).filter(
    (b): b is PartitionBucket => Boolean(b && (b.coreNode || b.realNodes.length > 0)),
  );

  // Compute balanced partition anchor coordinates
  const centers = new Map<AtlasModuleId, { x: number; y: number }>();
  const padX = (showAllLabels ? 104 : 74) * gapScale;
  const padY = (showAllLabels ? 112 : 84) * gapScale;

  const layoutRow = (
    row: PartitionBucket[],
    baseY: number,
    arcDir: 1 | -1,
  ): void => {
    if (row.length === 0) return;
    if (row.length === 1) {
      centers.set(row[0].id, { x: 0, y: Math.round(baseY) });
      return;
    }
    const xs: number[] = [0];
    for (let i = 1; i < row.length; i += 1) {
      const step = row[i - 1].estimatedRadius + row[i].estimatedRadius + padX;
      xs.push(xs[i - 1] + step);
    }
    const midX = (xs[0] + xs[xs.length - 1]) / 2;
    row.forEach((b, i) => {
      const norm = row.length > 1 ? (i / (row.length - 1)) * 2 - 1 : 0; // -1..1
      const waveY = row.length >= 3 ? arcDir * (norm * norm) * 28 : 0;
      centers.set(b.id, {
        x: Math.round(xs[i] - midX),
        y: Math.round(baseY + waveY),
      });
    });
  };

  if (activeOntic.length > 0 && activeEpistemic.length > 0) {
    const maxTopR = Math.max(...activeOntic.map((b) => b.estimatedRadius));
    const maxBotR = Math.max(...activeEpistemic.map((b) => b.estimatedRadius));
    const rowSep = maxTopR + maxBotR + padY;
    layoutRow(activeOntic, -rowSep * 0.5, 1);
    layoutRow(activeEpistemic, rowSep * 0.5, -1);
  } else if (activeOntic.length > 0) {
    layoutRow(activeOntic, 0, 1);
  } else if (activeEpistemic.length > 0) {
    layoutRow(activeEpistemic, 0, -1);
  }

  const placements = new Map<string, SpiralNodePlacement>();
  const clusterBoundsByNodeId = new Map<string, SpiralBounds>();

  // Place nodes symmetrically 360° around each partition's anchor center
  for (const bucket of [...activeOntic, ...activeEpistemic]) {
    const center = centers.get(bucket.id) ?? { x: 0, y: 0 };
    const { x: gx, y: gy } = center;
    const realIds = new Set(bucket.realNodes.map((n) => n.id));
    const realById = new Map(bucket.realNodes.map((n) => [n.id, n]));

    // Build intra-partition tree
    const childrenById = new Map<string, string[]>();
    for (const n of bucket.realNodes) childrenById.set(n.id, []);
    const intraRoots: ForestNode[] = [];

    for (const n of bucket.realNodes) {
      if (n.parentId && realIds.has(n.parentId)) {
        childrenById.get(n.parentId)!.push(n.id);
      } else {
        intraRoots.push(n);
      }
    }

    const sortBySizeAndName = (ids: string[]) =>
      ids.sort((a, b) => {
        const na = realById.get(a);
        const nb = realById.get(b);
        return (
          (nb?.totalEntityDescendants ?? 0) - (na?.totalEntityDescendants ?? 0) ||
          (na?.name ?? a).localeCompare(nb?.name ?? b, 'zh-CN')
        );
      });

    intraRoots.sort(
      (a, b) =>
        b.totalEntityDescendants - a.totalEntityDescendants ||
        a.name.localeCompare(b.name, 'zh-CN'),
    );
    for (const list of childrenById.values()) sortBySizeAndName(list);

    const recordPlacement = (
      id: string,
      rawX: number,
      rawY: number,
      tier: 0 | 1 | 2,
      angleFromCore: number,
    ) => {
      const dragged = draggedPositions?.get(id);
      const x = dragged ? dragged.x : Math.round(rawX * 10) / 10;
      const y = dragged ? dragged.y : Math.round(rawY * 10) / 10;
      placements.set(id, {
        id,
        x,
        y,
        partitionId: bucket.id,
        domain: bucket.domain,
        tier,
        angleFromCore,
        spin: bucket.spin,
        clusterCenterX: gx,
        clusterCenterY: gy,
      });
    };

    // Place partition core (virtual module node, or single root when no virtual module)
    let hubIds: string[] = [];
    if (bucket.coreNode) {
      recordPlacement(bucket.coreNode.id, gx, gy, 0, 0);
      if (intraRoots.length === 1) {
        const soleRoot = intraRoots[0];
        const soleKids = childrenById.get(soleRoot.id) ?? [];
        if (soleKids.length >= 2) {
          // Place the sole root cleanly near the core so its sub-branches wrap a full 360°
          const rSole = 30 * radiusScale;
          const aSole = bucket.phase0;
          recordPlacement(
            soleRoot.id,
            gx + Math.cos(aSole) * rSole,
            gy + Math.sin(aSole) * rSole,
            1,
            aSole,
          );
          hubIds = soleKids;
        } else {
          hubIds = [soleRoot.id];
        }
      } else {
        hubIds = intraRoots.map((r) => r.id);
      }
    } else if (intraRoots.length === 1) {
      const soleRoot = intraRoots[0];
      recordPlacement(soleRoot.id, gx, gy, 0, 0);
      hubIds = childrenById.get(soleRoot.id) ?? [];
    } else {
      hubIds = intraRoots.map((r) => r.id);
    }

    // Collect ordered outer descendants per hub (DFS order keeps siblings contiguous)
    const collectSubtree = (
      rootId: string,
    ): { midNodes: string[]; leafNodes: string[] } => {
      const midNodes: string[] = [];
      const leafNodes: string[] = [];
      const walk = (uid: string, depth: number) => {
        const kids = childrenById.get(uid) ?? [];
        if (depth >= 1) {
          if (kids.length > 0 && depth === 1) {
            midNodes.push(uid);
          } else {
            leafNodes.push(uid);
          }
        }
        for (const cid of kids) walk(cid, depth + 1);
      };
      walk(rootId, 0);
      return { midNodes, leafNodes };
    };

    const hubBranches = hubIds.map((hid) => {
      const sub = collectSubtree(hid);
      const outerCount = sub.midNodes.length + sub.leafNodes.length;
      return {
        hubId: hid,
        midNodes: sub.midNodes,
        leafNodes: sub.leafNodes,
        weight: Math.max(1, outerCount),
      };
    });

    const totalWeight = hubBranches.reduce((sum, br) => sum + br.weight, 0);
    const totalOuterLeaves = hubBranches.reduce(
      (sum, br) => sum + br.leafNodes.length,
      0,
    );

    // Choose concentric shells based on both hub density (flat ontologies like steel) and leaf density
    const staggerHubs = hubBranches.length > 8;
    const hubRingRadii =
      hubBranches.length > 18
        ? [72 * radiusScale, 114 * radiusScale]
        : staggerHubs
          ? [66 * radiusScale, 102 * radiusScale]
          : [
              (hubBranches.length <= 2 ? 44 : hubBranches.length <= 5 ? 54 : 64) *
                radiusScale,
            ];
    const outerShells = staggerHubs
      ? totalOuterLeaves <= 10
        ? [132, 160]
        : [134, 164, 192]
      : totalOuterLeaves <= 10
        ? [78, 102]
        : totalOuterLeaves <= 22
          ? [86, 114]
          : [88, 118, 146];

    let runningWeight = 0;
    let globalLeafSlot = 0;

    hubBranches.forEach((br, brIdx) => {
      const span =
        totalWeight > 0 ? (br.weight / totalWeight) * Math.PI * 2 : Math.PI * 2;
      const startAng =
        bucket.phase0 +
        (totalWeight > 0 ? (runningWeight / totalWeight) * Math.PI * 2 : 0);
      const centerAng = startAng + span * 0.5;
      const hubAngle = centerAng - bucket.spin * SWIRL_STRENGTH * 0.2;
      const r1 = hubRingRadii[brIdx % hubRingRadii.length];

      // Place Tier 1 inner-ring hub
      recordPlacement(
        br.hubId,
        gx + Math.cos(hubAngle) * r1,
        gy + Math.sin(hubAngle) * r1,
        1,
        hubAngle,
      );

      // Place intermediate tier-1.5 sub-hubs (if any) evenly inside the branch sector
      if (br.midNodes.length > 0) {
        const rMid = (staggerHubs ? 124 : 74) * radiusScale;
        br.midNodes.forEach((midId, mi) => {
          const frac = (mi + 0.5) / br.midNodes.length;
          const midAng =
            startAng + frac * span + bucket.spin * SWIRL_STRENGTH * 0.14;
          recordPlacement(
            midId,
            gx + Math.cos(midAng) * rMid,
            gy + Math.sin(midAng) * rMid,
            1,
            midAng,
          );
        });
      }

      // Place outer leaves symmetrically along staggered concentric spiral shells
      const leafCount = br.leafNodes.length;
      if (leafCount > 0) {
        br.leafNodes.forEach((lfId, li) => {
          const frac = (li + 0.5) / leafCount;
          const slotAngle = startAng + frac * span;
          const baseShell = outerShells[globalLeafSlot % outerShells.length];
          const shellR = baseShell * radiusScale;
          const spiralTwist =
            bucket.spin * SWIRL_STRENGTH * ((baseShell - 44) / 56) * 0.42;
          const finalAngle = slotAngle + spiralTwist;
          recordPlacement(
            lfId,
            gx + Math.cos(finalAngle) * shellR,
            gy + Math.sin(finalAngle) * shellR,
            2,
            finalAngle,
          );
          globalLeafSlot += 1;
        });
      }

      runningWeight += br.weight;
    });

    // Compute exact bounding box for this partition (used for smooth focus-on-core)
    const partIds = [
      ...(bucket.coreNode ? [bucket.coreNode.id] : []),
      ...bucket.realNodes.map((n) => n.id),
    ];
    let pMinX = Infinity;
    let pMaxX = -Infinity;
    let pMinY = Infinity;
    let pMaxY = -Infinity;
    for (const pid of partIds) {
      const pl = placements.get(pid);
      if (!pl) continue;
      if (pl.x - 56 < pMinX) pMinX = pl.x - 56;
      if (pl.x + 56 > pMaxX) pMaxX = pl.x + 56;
      if (pl.y - 36 < pMinY) pMinY = pl.y - 36;
      if (pl.y + 36 > pMaxY) pMaxY = pl.y + 36;
    }
    if (Number.isFinite(pMinX) && bucket.coreNode) {
      clusterBoundsByNodeId.set(bucket.coreNode.id, {
        minX: pMinX,
        maxX: pMaxX,
        minY: pMinY,
        maxY: pMaxY,
      });
    }
  }

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const pl of placements.values()) {
    const padXNode = showAllLabels ? 78 : 54;
    const padYNode = showAllLabels ? 34 : 26;
    if (pl.x - padXNode < minX) minX = pl.x - padXNode;
    if (pl.x + padXNode > maxX) maxX = pl.x + padXNode;
    if (pl.y - padYNode < minY) minY = pl.y - padYNode;
    if (pl.y + padYNode > maxY) maxY = pl.y + padYNode;
  }

  if (!Number.isFinite(minX)) {
    minX = -240;
    maxX = 240;
    minY = -180;
    maxY = 180;
  }

  return {
    placements,
    clusterBoundsByNodeId,
    masterBounds: { minX, maxX, minY, maxY },
    partitionIdByNodeId,
  };
}
