import {
  ATLAS_V1_MODULES,
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type EntityType,
  type RelationType,
} from '../types/ontology';
import { stripModulePrefix } from './termHelpers';

export const VIRTUAL_MODULE_PREFIX = 'vmod::';

export interface ForestNode {
  id: string;
  isVirtualModule: boolean;
  code: string | null; // real entity code when !isVirtualModule
  name: string;
  module: string;
  level: number; // 1-based depth in unified forest
  parentId: string | null;
  childIds: string[];
  totalEntityDescendants: number; // number of real entities strictly below this node
}

export interface HierarchyForest {
  useVirtualModuleL1: boolean;
  maxLevel: number;
  defaultPresetLevel: number;
  rootIds: string[];
  nodesById: Map<string, ForestNode>;
}

export interface RolledUpEdgeSummary {
  key: string;
  sourceId: string;
  targetId: string;
  sourceName: string;
  targetName: string;
  count: number;
  relationNames: string[];
  sampleTriples: Array<{
    relName: string;
    srcName: string;
    tgtName: string;
  }>;
}

export interface VisibleProjection {
  visibleNodes: Array<{
    node: ForestNode;
    isCollapsed: boolean;
    hiddenEntityCount: number;
    hiddenDirectChildCount: number;
  }>;
  visibleIdSet: Set<string>;
  visibleRepByEntityCode: Map<string, string>;
  structuralLinks: Array<{
    key: string;
    sourceId: string;
    targetId: string;
    isVirtualModuleLink: boolean;
  }>;
  directRelationEdges: Array<{
    key: string;
    relCode: string;
    relName: string;
    sourceCode: string;
    targetCode: string;
  }>;
  rolledUpEdges: RolledUpEdgeSummary[];
  internalFoldedRelationCount: number;
  visibleRealEntityCount: number;
  hiddenRealEntityCount: number;
}

export function normalizeRelEndpoints(raw: string | string[] | undefined): string[] {
  if (!raw) return [];
  return Array.isArray(raw) ? raw.filter(Boolean) : [raw];
}

/**
 * Build unified hierarchy forest:
 * - If real L1 root count <= 12 (e.g. `alu` / `lfp` with 3 L1 roots), uses 100% authentic `parent` (`is_a`) hierarchy,
 *   with `defaultPresetLevel = 2` (`L1 + L2` skeleton).
 * - If real L1 root count > 12 (flat root ontology like `steel` with 84 parentless entities),
 *   uses verbatim `entity.module` as virtual `L1` containers (`vmod::<module>`),
 *   with `defaultPresetLevel = 1` (module hubs folded cleanly on initial open).
 */
export function buildHierarchyForest(
  entities: EntityType[],
  fallbackModuleName = '未分组模块',
  resolvePartition?: (ent: EntityType) => AtlasModuleId,
): HierarchyForest {
  const entByCode = new Map(entities.map((e) => [e.code, e]));

  const hasParentCycle = (ent: EntityType): boolean => {
    let cur: string | null | undefined = ent.parent;
    const seen = new Set<string>([ent.code]);
    while (cur && entByCode.has(cur)) {
      if (seen.has(cur)) return true;
      seen.add(cur);
      cur = entByCode.get(cur)?.parent;
    }
    return false;
  };

  // Detect authentic real roots first to determine whether virtual L1 partition cores apply
  const rawRealRoots: EntityType[] = [];
  for (const e of entities) {
    const p = e.parent;
    if (!p || p === e.code || !entByCode.has(p) || hasParentCycle(e)) {
      rawRealRoots.push(e);
    }
  }

  const useVirtualModuleL1 = rawRealRoots.length > 12;
  const partitionByCode = new Map<string, AtlasModuleId>();
  if (useVirtualModuleL1 && resolvePartition) {
    for (const e of entities) {
      partitionByCode.set(e.code, resolvePartition(e));
    }
  }

  const realRoots: EntityType[] = [];
  const realChildrenByParent = new Map<string, EntityType[]>();
  for (const e of entities) {
    realChildrenByParent.set(e.code, []);
  }

  for (const e of entities) {
    const p = e.parent;
    if (!p || p === e.code || !entByCode.has(p) || hasParentCycle(e)) {
      realRoots.push(e);
      continue;
    }
    // When using canonical M1-M8 virtual partition cores, keep each entity anchored
    // under its own partition core so partition counts match the top filter bar 1:1.
    if (
      useVirtualModuleL1 &&
      resolvePartition &&
      partitionByCode.get(e.code) !== partitionByCode.get(p)
    ) {
      realRoots.push(e);
      continue;
    }
    realChildrenByParent.get(p)!.push(e);
  }

  const nodesById = new Map<string, ForestNode>();
  const rootIds: string[] = [];

  const attachRealSubtree = (
    ent: EntityType,
    parentId: string | null,
    level: number,
  ): number => {
    const kids = realChildrenByParent.get(ent.code) ?? [];
    const node: ForestNode = {
      id: ent.code,
      isVirtualModule: false,
      code: ent.code,
      name: ent.name,
      module: ent.module || '',
      level,
      parentId,
      childIds: kids.map((k) => k.code),
      totalEntityDescendants: 0,
    };
    nodesById.set(node.id, node);

    let desc = 0;
    for (const k of kids) {
      desc += 1 + attachRealSubtree(k, node.id, level + 1);
    }
    node.totalEntityDescendants = desc;
    return desc;
  };

  if (!useVirtualModuleL1) {
    for (const r of realRoots) {
      rootIds.push(r.code);
      attachRealSubtree(r, null, 1);
    }
  } else if (resolvePartition) {
    // Group realRoots under canonical M1-M8 virtual L1 partition cores (1:1 with top bar)
    const rootsByPartition = new Map<AtlasModuleId, EntityType[]>();
    for (const r of realRoots) {
      const pid = partitionByCode.get(r.code) ?? resolvePartition(r);
      const arr = rootsByPartition.get(pid) ?? [];
      arr.push(r);
      rootsByPartition.set(pid, arr);
    }

    for (const modMeta of ATLAS_V1_MODULES) {
      const modRoots = rootsByPartition.get(modMeta.id);
      if (!modRoots || modRoots.length === 0) continue;
      const vId = `${VIRTUAL_MODULE_PREFIX}${modMeta.id}`;
      rootIds.push(vId);
      const vNode: ForestNode = {
        id: vId,
        isVirtualModule: true,
        code: null,
        name: ATLAS_V1_MODULE_MAP[modMeta.id].name,
        module: modMeta.id,
        level: 1,
        parentId: null,
        childIds: modRoots.map((r) => r.code),
        totalEntityDescendants: 0,
      };
      nodesById.set(vId, vNode);

      let desc = 0;
      for (const r of modRoots) {
        desc += 1 + attachRealSubtree(r, vId, 2);
      }
      vNode.totalEntityDescendants = desc;
    }
  } else {
    // Fallback: group realRoots under verbatim module virtual L1 nodes
    const rootsByMod = new Map<string, EntityType[]>();
    for (const r of realRoots) {
      const mod = (r.module || '').trim() || fallbackModuleName;
      const arr = rootsByMod.get(mod) ?? [];
      arr.push(r);
      rootsByMod.set(mod, arr);
    }

    const sortedMods = Array.from(rootsByMod.entries()).sort(
      (a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0], 'zh-CN'),
    );

    for (const [modName, modRoots] of sortedMods) {
      const vId = `${VIRTUAL_MODULE_PREFIX}${modName}`;
      const cleanModName = stripModulePrefix(modName) || modName;
      rootIds.push(vId);
      const vNode: ForestNode = {
        id: vId,
        isVirtualModule: true,
        code: null,
        name: cleanModName,
        module: cleanModName,
        level: 1,
        parentId: null,
        childIds: modRoots.map((r) => r.code),
        totalEntityDescendants: 0,
      };
      nodesById.set(vId, vNode);

      let desc = 0;
      for (const r of modRoots) {
        desc += 1 + attachRealSubtree(r, vId, 2);
      }
      vNode.totalEntityDescendants = desc;
    }
  }

  let maxLevel = 1;
  for (const n of nodesById.values()) {
    if (n.level > maxLevel) maxLevel = n.level;
  }

  const defaultPresetLevel = useVirtualModuleL1
    ? 1
    : Math.min(2, maxLevel);

  return {
    useVirtualModuleL1,
    maxLevel,
    defaultPresetLevel,
    rootIds,
    nodesById,
  };
}

/**
 * Collapse all parent nodes at `level >= targetLevel` so levels `1..targetLevel` are visible.
 * Pass `targetLevel >= forest.maxLevel` (or `Infinity`) to unfold everything.
 */
export function buildCollapsedSetForPreset(
  forest: HierarchyForest,
  targetLevel: number,
): Set<string> {
  if (targetLevel >= forest.maxLevel) {
    return new Set<string>();
  }
  const collapsed = new Set<string>();
  for (const node of forest.nodesById.values()) {
    if (node.childIds.length > 0 && node.level >= targetLevel) {
      collapsed.add(node.id);
    }
  }
  return collapsed;
}

/**
 * Strictly unfold ONE layer below `targetId`:
 * removes `targetId` from `collapsed`, while adding any direct child of `targetId`
 * that itself has children to `collapsed` so grandchildren remain neatly folded.
 */
export function expandForestNodeOneLayer(
  forest: HierarchyForest,
  prevCollapsed: ReadonlySet<string>,
  targetId: string,
): Set<string> {
  const next = new Set(prevCollapsed);
  next.delete(targetId);
  const node = forest.nodesById.get(targetId);
  if (!node) return next;

  for (const childId of node.childIds) {
    const child = forest.nodesById.get(childId);
    if (child && child.childIds.length > 0) {
      next.add(childId);
    }
  }
  return next;
}

export function collapseForestNodeSubtree(
  prevCollapsed: ReadonlySet<string>,
  targetId: string,
): Set<string> {
  const next = new Set(prevCollapsed);
  next.add(targetId);
  return next;
}

/**
 * Auto-unfold ONLY the ancestor path(s) leading to `targetCodes` (e.g. search hits,
 * left-tree selection of a deep node, or diff entries), keeping off-path subtrees folded.
 */
export function unfoldPathsToTargetCodes(
  forest: HierarchyForest,
  prevCollapsed: ReadonlySet<string>,
  targetCodes: Iterable<string>,
): Set<string> {
  const targets = Array.from(targetCodes).filter((c) => forest.nodesById.has(c));
  if (targets.length === 0) return new Set(prevCollapsed);

  // Collect every ancestor that must be open and every node sitting on an active target path
  const ancestorsToOpen = new Set<string>();
  const onUnfoldChain = new Set<string>();

  for (const code of targets) {
    onUnfoldChain.add(code);
    let cur = forest.nodesById.get(code)?.parentId ?? null;
    while (cur && forest.nodesById.has(cur)) {
      ancestorsToOpen.add(cur);
      onUnfoldChain.add(cur);
      cur = forest.nodesById.get(cur)?.parentId ?? null;
    }
  }

  const next = new Set(prevCollapsed);
  for (const ancId of ancestorsToOpen) {
    const wasCollapsed = next.has(ancId);
    next.delete(ancId);
    if (wasCollapsed) {
      // Preserve 1-layer discipline for sibling branches under `ancId` that are NOT on the target chain
      const ancNode = forest.nodesById.get(ancId);
      for (const siblingId of ancNode?.childIds ?? []) {
        if (!onUnfoldChain.has(siblingId)) {
          const sib = forest.nodesById.get(siblingId);
          if (sib && sib.childIds.length > 0) {
            next.add(siblingId);
          }
        }
      }
    }
  }

  return next;
}

/**
 * Project the forest and all business relations onto the currently visible node set.
 */
export function projectForestToVisibleGraph(params: {
  forest: HierarchyForest;
  collapsedIds: ReadonlySet<string>;
  allowedEntityCodes: ReadonlySet<string>;
  relations: RelationType[];
  showRollupEdges: boolean;
}): VisibleProjection {
  const {
    forest,
    collapsedIds,
    allowedEntityCodes,
    relations,
    showRollupEdges,
  } = params;

  // Precompute how many `allowedEntityCodes` exist strictly inside each node's subtree
  const allowedSubtreeCount = new Map<string, number>();
  const countSubtree = (nodeId: string): number => {
    const node = forest.nodesById.get(nodeId);
    if (!node) return 0;
    let sum = 0;
    for (const cid of node.childIds) {
      const child = forest.nodesById.get(cid);
      if (!child) continue;
      if (!child.isVirtualModule && child.code && allowedEntityCodes.has(child.code)) {
        sum += 1;
      }
      sum += countSubtree(cid);
    }
    allowedSubtreeCount.set(nodeId, sum);
    return sum;
  };
  for (const rId of forest.rootIds) {
    countSubtree(rId);
  }

  const visibleNodes: VisibleProjection['visibleNodes'] = [];
  const visibleIdSet = new Set<string>();
  const structuralLinks: VisibleProjection['structuralLinks'] = [];
  const visibleRepByEntityCode = new Map<string, string>();

  const assignHiddenSubtreeRep = (nodeId: string, repId: string) => {
    const node = forest.nodesById.get(nodeId);
    if (!node) return;
    if (!node.isVirtualModule && node.code && allowedEntityCodes.has(node.code)) {
      visibleRepByEntityCode.set(node.code, repId);
    }
    for (const cid of node.childIds) {
      assignHiddenSubtreeRep(cid, repId);
    }
  };

  const countDirectVisibleChildren = (parentId: string): number => {
    const parent = forest.nodesById.get(parentId);
    if (!parent) return 0;
    let count = 0;
    const collect = (cid: string) => {
      const child = forest.nodesById.get(cid);
      if (!child) return;
      const childSelfAllowed =
        !child.isVirtualModule &&
        Boolean(child.code && allowedEntityCodes.has(child.code));
      if (childSelfAllowed) {
        count += 1;
        return;
      }
      if ((allowedSubtreeCount.get(cid) ?? 0) > 0) {
        for (const gcid of child.childIds) {
          collect(gcid);
        }
      }
    };
    for (const cid of parent.childIds) {
      collect(cid);
    }
    return count;
  };

  let visibleRealEntityCount = 0;

  const walk = (nodeId: string, visibleParentId: string | null) => {
    const node = forest.nodesById.get(nodeId);
    if (!node) return;

    const selfAllowed =
      !node.isVirtualModule && Boolean(node.code && allowedEntityCodes.has(node.code));
    const descAllowedCount = allowedSubtreeCount.get(nodeId) ?? 0;

    if (!selfAllowed && descAllowedCount === 0) {
      return;
    }

    // When a non-virtual ancestor is excluded by the active filter, skip rendering it
    // and re-attach its matching descendants to the nearest visible parent so visible
    // entity counts never exceed the filtered pool.
    if (!node.isVirtualModule && !selfAllowed) {
      for (const cid of node.childIds) {
        walk(cid, visibleParentId);
      }
      return;
    }

    const isCollapsed = node.childIds.length > 0 && descAllowedCount > 0 && collapsedIds.has(nodeId);
    const hiddenEntityCount = isCollapsed ? descAllowedCount : 0;
    const hiddenDirectChildCount = isCollapsed ? countDirectVisibleChildren(nodeId) : 0;

    visibleNodes.push({
      node,
      isCollapsed,
      hiddenEntityCount,
      hiddenDirectChildCount,
    });
    visibleIdSet.add(nodeId);

    if (!node.isVirtualModule && node.code) {
      visibleRealEntityCount += 1;
      visibleRepByEntityCode.set(node.code, nodeId);
    }

    if (visibleParentId) {
      structuralLinks.push({
        key: `inherit:${nodeId}->${visibleParentId}`,
        sourceId: nodeId,
        targetId: visibleParentId,
        isVirtualModuleLink:
          Boolean(forest.nodesById.get(visibleParentId)?.isVirtualModule),
      });
    }

    if (isCollapsed) {
      for (const cid of node.childIds) {
        assignHiddenSubtreeRep(cid, nodeId);
      }
      return;
    }

    for (const cid of node.childIds) {
      walk(cid, nodeId);
    }
  };

  for (const rId of forest.rootIds) {
    walk(rId, null);
  }

  const directRelationEdges: VisibleProjection['directRelationEdges'] = [];
  const directSeen = new Set<string>();
  const rollupMap = new Map<string, RolledUpEdgeSummary>();
  let internalFoldedRelationCount = 0;

  for (const rel of relations) {
    const srcs = normalizeRelEndpoints(rel.source);
    const tgts = normalizeRelEndpoints(rel.target);
    for (const s of srcs) {
      for (const t of tgts) {
        if (!allowedEntityCodes.has(s) || !allowedEntityCodes.has(t)) continue;
        const repS = visibleRepByEntityCode.get(s);
        const repT = visibleRepByEntityCode.get(t);
        if (!repS || !repT) continue;

        const isDirect = repS === s && repT === t;
        if (isDirect) {
          const dKey = `rel:${rel.code}:${s}->${t}`;
          if (!directSeen.has(dKey)) {
            directSeen.add(dKey);
            directRelationEdges.push({
              key: dKey,
              relCode: rel.code,
              relName: rel.name,
              sourceCode: s,
              targetCode: t,
            });
          }
          continue;
        }

        if (repS === repT) {
          internalFoldedRelationCount += 1;
          continue;
        }

        if (!showRollupEdges) continue;

        const rKey = `rollup:${repS}==>${repT}`;
        const srcEntName = forest.nodesById.get(s)?.name ?? s;
        const tgtEntName = forest.nodesById.get(t)?.name ?? t;
        const existing = rollupMap.get(rKey);
        if (existing) {
          existing.count += 1;
          if (!existing.relationNames.includes(rel.name)) {
            existing.relationNames.push(rel.name);
          }
          if (existing.sampleTriples.length < 7) {
            existing.sampleTriples.push({
              relName: rel.name,
              srcName: srcEntName,
              tgtName: tgtEntName,
            });
          }
        } else {
          rollupMap.set(rKey, {
            key: rKey,
            sourceId: repS,
            targetId: repT,
            sourceName: forest.nodesById.get(repS)?.name ?? repS,
            targetName: forest.nodesById.get(repT)?.name ?? repT,
            count: 1,
            relationNames: [rel.name],
            sampleTriples: [
              { relName: rel.name, srcName: srcEntName, tgtName: tgtEntName },
            ],
          });
        }
      }
    }
  }

  return {
    visibleNodes,
    visibleIdSet,
    visibleRepByEntityCode,
    structuralLinks,
    directRelationEdges,
    rolledUpEdges: Array.from(rollupMap.values()),
    internalFoldedRelationCount,
    visibleRealEntityCount,
    hiddenRealEntityCount: Math.max(
      0,
      allowedEntityCodes.size - visibleRealEntityCount,
    ),
  };
}
