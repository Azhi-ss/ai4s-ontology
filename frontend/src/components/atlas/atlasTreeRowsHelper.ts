import {
  ATLAS_V1_MODULES,
  type AtlasModuleId,
  type EntityType,
  type OntologyBundle,
  type ProcessStageId,
  type UnifiedTermItem,
} from '../../types/ontology';
import type { HierarchyForest } from '../atlasHierarchyFolding';
import type { TreeRowItem } from './AtlasConceptTreePane';

const KNOWN_STAGES = new Set<string>(['recipe', 'process', 'characterize', 'quality']);
const KNOWN_ATLAS_MODULES = new Set<string>(ATLAS_V1_MODULES.map((m) => m.id));

/**
 * Generic fallback M1–M8 classification rules used strictly when a bundle response
 * lacks backend-computed `atlas_module_assignments` (zero domain-specific codes).
 */
const ATLAS_GENERIC_KEYWORDS: ReadonlyArray<[string, AtlasModuleId]> = (
  [
    ['服役失效', 'M5'],
    ['服役寿命', 'M5'],
    ['在役衰减', 'M5'],
    ['长期服役', 'M5'],
    ['蠕变失效', 'M5'],
    ['疲劳寿命', 'M5'],
    ['服役', 'M5'],
    ['检测设备', 'M6'],
    ['分析仪', 'M6'],
    ['衍射仪', 'M6'],
    ['光谱仪', 'M6'],
    ['显微镜', 'M6'],
    ['传感器', 'M6'],
    ['仪器', 'M6'],
    ['软件版本', 'M6'],
    ['算法模型', 'M6'],
    ['表征活动', 'M7'],
    ['检测活动', 'M7'],
    ['检验活动', 'M7'],
    ['取样', 'M7'],
    ['制样', 'M7'],
    ['表征', 'M7'],
    ['检测', 'M7'],
    ['检验', 'M7'],
    ['试验', 'M7'],
    ['仿真', 'M7'],
    ['数据集', 'M8'],
    ['原始数据', 'M8'],
    ['检测结果', 'M8'],
    ['测量结果', 'M8'],
    ['合格判定', 'M8'],
    ['质量判定', 'M8'],
    ['质量评价', 'M8'],
    ['质量', 'M8'],
    ['量值', 'M8'],
    ['单位', 'M8'],
    ['规范文件', 'M8'],
    ['研究文献', 'M8'],
    ['证据', 'M8'],
    ['晶体结构', 'M3'],
    ['显微组织', 'M3'],
    ['微观组织', 'M3'],
    ['晶粒', 'M3'],
    ['晶界', 'M3'],
    ['粒径', 'M3'],
    ['形貌', 'M3'],
    ['孔隙', 'M3'],
    ['界面', 'M3'],
    ['物相', 'M3'],
    ['晶相', 'M3'],
    ['组织', 'M3'],
    ['本征性能', 'M4'],
    ['固有性能', 'M4'],
    ['量种', 'M4'],
    ['量纲', 'M4'],
    ['工艺', 'M2'],
    ['工序', 'M2'],
    ['制备', 'M2'],
    ['热处理', 'M2'],
    ['条件', 'M2'],
    ['成分', 'M1'],
    ['配方', 'M1'],
    ['配比', 'M1'],
    ['原料', 'M1'],
    ['前驱体', 'M1'],
    ['牌号', 'M1'],
    ['化学', 'M1'],
    ['材料', 'M1'],
  ] as Array<[string, AtlasModuleId]>
).sort((a, b) => b[0].length - a[0].length);

export function inferAtlasModuleForTerm(
  moduleField: string | null | undefined,
  name: string,
): AtlasModuleId | null {
  const key = (moduleField ?? '').trim();
  if (KNOWN_ATLAS_MODULES.has(key.toUpperCase())) {
    return key.toUpperCase() as AtlasModuleId;
  }
  const haystack = `${key} ${name}`;
  for (const [kw, mid] of ATLAS_GENERIC_KEYWORDS) {
    if (haystack.includes(kw)) return mid;
  }
  return null;
}

export function buildAtlasModuleLookup(params: {
  allTerms: UnifiedTermItem[];
  atlasModuleAssignments?: Record<string, AtlasModuleId[]>;
  atlasPrimaryModule?: Record<string, AtlasModuleId>;
  atlasModuleCounts?: Record<string, number>;
}): {
  termToModules: Map<string, AtlasModuleId[]>;
  termToPrimary: Map<string, AtlasModuleId>;
  moduleCounts: Record<AtlasModuleId, number>;
} {
  const { allTerms, atlasModuleAssignments, atlasPrimaryModule, atlasModuleCounts } = params;
  const termToModules = new Map<string, AtlasModuleId[]>();
  const termToPrimary = new Map<string, AtlasModuleId>();

  const entries = Object.entries(atlasModuleAssignments ?? {});
  const keysAreModules =
    entries.length > 0 && entries.some(([k]) => KNOWN_ATLAS_MODULES.has(k));

  if (entries.length > 0) {
    if (keysAreModules) {
      for (const [modKey, codes] of entries) {
        if (!KNOWN_ATLAS_MODULES.has(modKey) || !Array.isArray(codes)) continue;
        const mid = modKey as AtlasModuleId;
        for (const code of codes as unknown as string[]) {
          const prev = termToModules.get(code) ?? [];
          if (!prev.includes(mid)) termToModules.set(code, [...prev, mid]);
        }
      }
    } else {
      for (const [code, mods] of entries) {
        if (!Array.isArray(mods)) continue;
        const valid = mods.filter((m): m is AtlasModuleId => KNOWN_ATLAS_MODULES.has(m));
        if (valid.length > 0) {
          termToModules.set(code, valid);
        }
      }
    }
  }

  for (const [code, mid] of Object.entries(atlasPrimaryModule ?? {})) {
    if (KNOWN_ATLAS_MODULES.has(mid)) {
      termToPrimary.set(code, mid);
      const existing = termToModules.get(code) ?? [];
      if (!existing.includes(mid)) {
        termToModules.set(code, [mid, ...existing]);
      }
    }
  }

  // Fallback classification for terms not covered by backend maps
  for (const term of allTerms) {
    if (!termToModules.has(term.code)) {
      const inferred = inferAtlasModuleForTerm(term.module, `${term.name} ${term.code}`);
      if (inferred) {
        termToModules.set(term.code, [inferred]);
        if (!termToPrimary.has(term.code)) {
          termToPrimary.set(term.code, inferred);
        }
      }
    } else if (!termToPrimary.has(term.code)) {
      const first = termToModules.get(term.code)?.[0];
      if (first) termToPrimary.set(term.code, first);
    }
  }

  const computedCounts = Object.fromEntries(
    ATLAS_V1_MODULES.map((m) => [m.id, 0]),
  ) as Record<AtlasModuleId, number>;

  for (const term of allTerms) {
    const mods = termToModules.get(term.code) ?? [];
    for (const mid of mods) {
      computedCounts[mid] = (computedCounts[mid] ?? 0) + 1;
    }
  }

  const hasBackendCounts =
    atlasModuleCounts &&
    Object.values(atlasModuleCounts).some((val) => typeof val === 'number' && val > 0);

  if (hasBackendCounts && atlasModuleCounts) {
    const merged = { ...computedCounts };
    for (const m of ATLAS_V1_MODULES) {
      if (typeof atlasModuleCounts[m.id] === 'number') {
        merged[m.id] = atlasModuleCounts[m.id];
      }
    }
    return { termToModules, termToPrimary, moduleCounts: merged };
  }

  return { termToModules, termToPrimary, moduleCounts: computedCounts };
}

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
