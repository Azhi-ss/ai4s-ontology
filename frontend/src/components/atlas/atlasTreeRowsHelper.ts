import type {
  EntityType,
  OntologyBundle,
  ProcessStageId,
  UnifiedTermItem,
} from '../../types/ontology';
import type { HierarchyForest } from '../atlasHierarchyFolding';
import type { TreeRowItem } from './AtlasConceptTreePane';

const KNOWN_STAGES = new Set<string>(['recipe', 'process', 'characterize', 'quality']);

export function buildCodeToStagesMap(
  stageAssignments: Record<string, string[]>,
): Map<string, ProcessStageId[]> {
  const result = new Map<string, ProcessStageId[]>();
  const entries = Object.entries(stageAssignments || {});
  if (entries.length === 0) return result;

  const keysLookLikeStages = entries.some(([k]) => KNOWN_STAGES.has(k));

  if (keysLookLikeStages) {
    for (const [stageKey, codes] of entries) {
      if (!KNOWN_STAGES.has(stageKey) || !Array.isArray(codes)) continue;
      const stageId = stageKey as ProcessStageId;
      for (const code of codes) {
        const prev = result.get(code) ?? [];
        if (!prev.includes(stageId)) {
          result.set(code, [...prev, stageId]);
        }
      }
    }
  } else {
    for (const [code, stages] of entries) {
      if (!Array.isArray(stages)) continue;
      const valid = stages.filter((s): s is ProcessStageId => KNOWN_STAGES.has(s));
      if (valid.length > 0) {
        result.set(code, valid);
      }
    }
  }

  return result;
}

export function setsEqual(a: ReadonlySet<string>, b: ReadonlySet<string>): boolean {
  if (a.size !== b.size) return false;
  for (const item of a) {
    if (!b.has(item)) return false;
  }
  return true;
}

export function buildAtlasEntityTreeRows(params: {
  bundle: OntologyBundle | null;
  hierarchyForest: HierarchyForest;
  filteredEntities: Array<UnifiedTermItem & { kind: 'entity' }>;
  effectiveCollapsedIds: ReadonlySet<string>;
  hasActiveFilter: boolean;
  showDeprecated: boolean;
}): { entityTreeRows: TreeRowItem[]; hasChildEntities: Set<string> } {
  const {
    bundle,
    hierarchyForest,
    filteredEntities,
    effectiveCollapsedIds,
    hasActiveFilter,
    showDeprecated,
  } = params;

  const hasChildren = new Set<string>();
  for (const [fId, fNode] of hierarchyForest.nodesById.entries()) {
    if (!fNode.isVirtualModule && fNode.childIds.length > 0) {
      hasChildren.add(fId);
    }
  }

  if (!bundle) {
    return { entityTreeRows: [], hasChildEntities: hasChildren };
  }

  const entities = bundle.entity_types.filter((e) =>
    showDeprecated ? true : e.lifecycle_status !== 'deprecated',
  );
  const matchingSet = new Set(filteredEntities.map((e) => e.code));
  const byCode = new Map(entities.map((e) => [e.code, e]));
  const childrenMap = new Map<string, EntityType[]>();
  const roots: EntityType[] = [];

  for (const e of entities) {
    if (e.parent && byCode.has(e.parent) && e.parent !== e.code) {
      const arr = childrenMap.get(e.parent) ?? [];
      arr.push(e);
      childrenMap.set(e.parent, arr);
    } else {
      roots.push(e);
    }
  }

  if (hasActiveFilter) {
    return {
      entityTreeRows: filteredEntities.map((e) => ({ entity: e, depth: 0 })),
      hasChildEntities: hasChildren,
    };
  }

  const rows: TreeRowItem[] = [];
  const visited = new Set<string>();

  const markSubtreeHidden = (parentCode: string) => {
    const stack = [...(childrenMap.get(parentCode) ?? [])];
    while (stack.length > 0) {
      const cur = stack.pop()!;
      if (visited.has(cur.code)) continue;
      visited.add(cur.code);
      for (const grand of childrenMap.get(cur.code) ?? []) {
        stack.push(grand);
      }
    }
  };

  const visit = (node: EntityType, depth: number) => {
    if (visited.has(node.code)) return;
    visited.add(node.code);
    if (matchingSet.has(node.code)) {
      rows.push({ entity: node, depth });
    }
    if (effectiveCollapsedIds.has(node.code)) {
      markSubtreeHidden(node.code);
      return;
    }
    for (const child of childrenMap.get(node.code) ?? []) {
      visit(child, depth + 1);
    }
  };

  for (const root of roots) {
    visit(root, 0);
  }
  for (const e of filteredEntities) {
    if (!visited.has(e.code)) {
      rows.push({ entity: e, depth: 0 });
    }
  }

  return { entityTreeRows: rows, hasChildEntities: hasChildren };
}
