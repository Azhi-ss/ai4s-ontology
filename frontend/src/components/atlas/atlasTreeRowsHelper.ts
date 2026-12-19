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
 * Deterministic legacy module -> M1–M8 mapping (mirrored from backend/workbench/modules.py)
 * used strictly as a client-side fallback when bundle response lacks `atlas_module_assignments`.
 */
const LEGACY_MODULE_TO_ATLAS: Record<string, AtlasModuleId> = {
  对象: 'M1',
  材料: 'M1',
  工序: 'M2',
  条件: 'M2',
  设备: 'M2',
  检测: 'M7',
  活动: 'M7',
  属性: 'M4',
  指标: 'M4',
  参数目录: 'M8',
  领域关系: 'M1',
  工艺执行: 'M2',
  工艺与条件: 'M2',
  工艺扩展: 'M2',
  工艺物料流: 'M2',
  工艺设备: 'M6',
  材料产品: 'M1',
  材料与追溯: 'M1',
  牌号订货: 'M1',
  炉批追溯: 'M1',
  组织与空间: 'M3',
  连接表面: 'M3',
  实验与计算: 'M7',
  质量与评级: 'M5',
  质量: 'M5',
  检验验收: 'M5',
  质量处置: 'M5',
  量值与测量: 'M8',
  参数计量: 'M8',
  来源与知识: 'M8',
  规范来源: 'M8',
  国内手册: 'M8',
  指标边界: 'M4',
};

const ATLAS_NAME_KEYWORDS: ReadonlyArray<[string, AtlasModuleId]> = (
  [
    ['失效', 'M5'],
    ['疲劳', 'M5'],
    ['腐蚀', 'M5'],
    ['磨损', 'M5'],
    ['寿命', 'M5'],
    ['衰减', 'M5'],
    ['循环性能', 'M5'],
    ['服役', 'M5'],
    ['工况', 'M5'],
    ['晶粒', 'M3'],
    ['晶界', 'M3'],
    ['金相', 'M3'],
    ['粒径', 'M3'],
    ['形貌', 'M3'],
    ['孔隙', 'M3'],
    ['界面', 'M3'],
    ['物相', 'M3'],
    ['晶体结构', 'M3'],
    ['组织', 'M3'],
    ['检测设备', 'M6'],
    ['仪器', 'M6'],
    ['设备', 'M6'],
    ['算法', 'M6'],
    ['模型', 'M6'],
    ['标准方法', 'M6'],
    ['表征', 'M7'],
    ['检测', 'M7'],
    ['检验', 'M7'],
    ['测量', 'M7'],
    ['试验', 'M7'],
    ['分析', 'M7'],
    ['仿真', 'M7'],
    ['工艺', 'M2'],
    ['烧结', 'M2'],
    ['熔炼', 'M2'],
    ['热处理', 'M2'],
    ['混合', 'M2'],
    ['干燥', 'M2'],
    ['研磨', 'M2'],
    ['球磨', 'M2'],
    ['参数', 'M2'],
    ['工序', 'M2'],
    ['成分', 'M1'],
    ['配方', 'M1'],
    ['配比', 'M1'],
    ['原料', 'M1'],
    ['前驱体', 'M1'],
    ['牌号', 'M1'],
    ['材料批', 'M1'],
    ['化学', 'M1'],
    ['量值', 'M8'],
    ['单位', 'M8'],
    ['数据', 'M8'],
    ['记录', 'M8'],
    ['图谱', 'M8'],
    ['结果', 'M8'],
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
  if (key in LEGACY_MODULE_TO_ATLAS) {
    return LEGACY_MODULE_TO_ATLAS[key];
  }
  const haystack = `${key} ${name}`;
  for (const [kw, mid] of ATLAS_NAME_KEYWORDS) {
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
