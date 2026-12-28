import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  AtlasModuleFilterId,
  AtlasModuleId,
  EntityType,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  SourceRecord,
  StageFilterId,
  UnifiedTermItem,
} from '../../types/ontology';
import {
  buildAtlasCeladonEntityGraph,
  buildYongxinOntologyIndex,
  type AtlasG6GraphResult,
  type AtlasLensMode,
} from '../atlasG6GraphBuilder';
import {
  VIRTUAL_MODULE_PREFIX,
  buildCollapsedSetForPreset,
  buildHierarchyForest,
  collapseForestNodeSubtree,
  expandForestNodeOneLayer,
  unfoldPathsToTargetCodes,
} from '../atlasHierarchyFolding';
import {
  buildAtlasEntityTreeRows,
  buildAtlasModuleLookup,
  buildCodeToStagesMap,
  inferAtlasModuleForTerm,
  setsEqual,
} from './atlasTreeRowsHelper';
import { useAtlasG6Controller } from './useAtlasG6Controller';

const EMPTY_STAGE_ASSIGNMENTS: Record<string, string[]> = {};
const EMPTY_DIFF_ENTRIES: PatchEntry[] = [];

/**
 * Pure helper that filters out user-excluded term codes from a merged bundle
 * and patch entries before passing them into the shared Atlas G6 stage.
 */
export function filterBundleAndPatchByExcludedCodes(
  bundle: OntologyBundle,
  patchEntries: PatchEntry[],
  excludedCodes?: ReadonlySet<string>,
): { bundle: OntologyBundle; patchEntries: PatchEntry[] } {
  if (!excludedCodes || excludedCodes.size === 0) {
    return { bundle, patchEntries };
  }
  return {
    bundle: {
      ...bundle,
      entity_types: bundle.entity_types.filter((e) => !excludedCodes.has(e.code)),
      relation_types: bundle.relation_types.filter((r) => !excludedCodes.has(r.code)),
      properties: bundle.properties.filter((p) => !excludedCodes.has(p.code)),
      parameter_catalog: bundle.parameter_catalog.filter(
        (pm) => !excludedCodes.has(pm.code),
      ),
    },
    patchEntries: patchEntries.filter((entry) => !excludedCodes.has(entry.code)),
  };
}

interface UseAtlasStageModelParams {
  bundle: OntologyBundle | null;
  domainId: string;
  selectedVersion: string;
  stageAssignments?: Record<string, string[]>;
  stageFilter?: StageFilterId;
  atlasModuleAssignments?: Record<string, AtlasModuleId[]>;
  atlasPrimaryModule?: Record<string, AtlasModuleId>;
  atlasModuleCounts?: Record<string, number>;
  atlasModuleFilter?: AtlasModuleFilterId;
  selectedCode: string | null;
  onSelectCode: (code: string) => void;
  onSelectionCleared?: () => void;
  diffEntries?: PatchEntry[];
  initialLens?: AtlasLensMode;
  active?: boolean;
}

export function useAtlasStageModel({
  bundle,
  domainId,
  selectedVersion,
  stageAssignments = EMPTY_STAGE_ASSIGNMENTS,
  stageFilter = 'all',
  atlasModuleAssignments,
  atlasPrimaryModule,
  atlasModuleCounts,
  atlasModuleFilter = 'all',
  selectedCode,
  onSelectCode,
  onSelectionCleared,
  diffEntries = EMPTY_DIFF_ENTRIES,
  initialLens,
  active = true,
}: UseAtlasStageModelParams) {
  const [activeLens, setActiveLens] = useState<AtlasLensMode>(() => {
    if (initialLens) return initialLens;
    return diffEntries.length > 0 ? 'entity' : 'tree';
  });
  const [searchQuery, setSearchQuery] = useState('');
  const [moduleFilter, setModuleFilter] = useState<string>('all');
  const [showDeprecated, setShowDeprecated] = useState<boolean>(false);
  const [showAllLabels, setShowAllLabels] = useState<boolean>(false);
  const [expandProperties, setExpandProperties] = useState<boolean>(false);
  const [overlayRelations, setOverlayRelations] = useState<boolean>(false);
  const [collapsedState, setCollapsedState] = useState<{
    domainKey: string;
    ids: Set<string>;
  }>({ domainKey: '', ids: new Set() });
  const [draggedVersion, setDraggedVersion] = useState(0);
  const [fitRequestTick, setFitRequestTick] = useState(0);
  const [selectionCleared, setSelectionCleared] = useState(false);
  const [focusedTreeRootCode, setFocusedTreeRootCode] = useState<string | null>(null);

  const prevNodePositionsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const pendingExpandOriginsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const draggedPositionsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const lastToggleAtRef = useRef<{ id: string; time: number }>({ id: '', time: 0 });
  const lastOwnerEntityRef = useRef<string | null>(null);
  const prevSelectedCodeRef = useRef<string | null>(selectedCode);

  useEffect(() => {
    if (selectedCode && selectedCode !== prevSelectedCodeRef.current) {
      setSelectionCleared(false);
    }
    prevSelectedCodeRef.current = selectedCode;
  }, [selectedCode]);

  useEffect(() => {
    setSelectionCleared(false);
    setFocusedTreeRootCode(null);
  }, [domainId, selectedVersion, atlasModuleFilter, stageFilter, moduleFilter]);

  const codeToStages = useMemo(
    () => buildCodeToStagesMap(stageAssignments),
    [stageAssignments],
  );

  const sourceMap = useMemo(() => {
    const map = new Map<string, SourceRecord>();
    for (const src of bundle?.sources ?? []) {
      map.set(src.id, src);
    }
    return map;
  }, [bundle]);

  const allTerms = useMemo<UnifiedTermItem[]>(() => {
    if (!bundle) return [];
    return [
      ...bundle.entity_types.map((e) => ({ ...e, kind: 'entity' as const })),
      ...bundle.relation_types.map((r) => ({ ...r, kind: 'relation' as const })),
      ...bundle.properties.map((p) => ({ ...p, kind: 'attribute' as const })),
      ...bundle.parameter_catalog.map((p) => ({ ...p, kind: 'parameter' as const })),
    ];
  }, [bundle]);

  const atlasModuleLookup = useMemo(
    () =>
      buildAtlasModuleLookup({
        allTerms,
        atlasModuleAssignments,
        atlasPrimaryModule,
        atlasModuleCounts,
      }),
    [allTerms, atlasModuleAssignments, atlasModuleCounts, atlasPrimaryModule],
  );

  const yongxinIndex = useMemo(
    () => buildYongxinOntologyIndex(bundle, showDeprecated),
    [bundle, showDeprecated],
  );

  const termByCode = useMemo(() => {
    const map = new Map<string, UnifiedTermItem>();
    for (const item of allTerms) {
      map.set(item.code, item);
    }
    return map;
  }, [allTerms]);

  const diffOpByCode = useMemo(() => {
    const map = new Map<string, PatchEntry['op']>();
    for (const entry of diffEntries) {
      map.set(entry.code, entry.op);
    }
    return map;
  }, [diffEntries]);

  const modules = useMemo(() => {
    const set = new Set<string>();
    for (const item of allTerms) {
      if (item.module) set.add(item.module);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b, 'zh-CN'));
  }, [allTerms]);

  useEffect(() => {
    setModuleFilter('all');
  }, [domainId]);

  const resolveEntityPartition = useCallback(
    (ent: EntityType): AtlasModuleId =>
      atlasModuleLookup.termToPrimary.get(ent.code) ??
      inferAtlasModuleForTerm(ent.module, `${ent.name} ${ent.code}`) ??
      'M1',
    [atlasModuleLookup.termToPrimary],
  );

  const hierarchyForest = useMemo(() => {
    const ents = (bundle?.entity_types ?? []).filter((e) =>
      showDeprecated ? true : e.lifecycle_status !== 'deprecated',
    );
    return buildHierarchyForest(
      ents,
      bundle?.domain_name || bundle?.domain_id || '核心模块',
      resolveEntityPartition,
    );
  }, [bundle, resolveEntityPartition, showDeprecated]);

  const l1PresetSet = useMemo(
    () => buildCollapsedSetForPreset(hierarchyForest, 1),
    [hierarchyForest],
  );
  const l2PresetSet = useMemo(
    () => buildCollapsedSetForPreset(hierarchyForest, 2),
    [hierarchyForest],
  );
  const fullPresetSet = useMemo(() => new Set<string>(), []);

  const currentDomainKey = bundle
    ? `${bundle.domain_id}::${bundle.version}::${showDeprecated ? 'dep' : 'act'}::${hierarchyForest.rootIds.join(',')}`
    : '';

  const collapsedIds = useMemo(() => {
    if (!bundle) return new Set<string>();
    if (collapsedState.domainKey === currentDomainKey) {
      return collapsedState.ids;
    }
    let initial = buildCollapsedSetForPreset(
      hierarchyForest,
      hierarchyForest.defaultPresetLevel,
    );
    if (diffEntries.length > 0) {
      initial = unfoldPathsToTargetCodes(
        hierarchyForest,
        initial,
        diffEntries.map((d) => d.code),
      );
    }
    return initial;
  }, [bundle, collapsedState, currentDomainKey, diffEntries, hierarchyForest]);

  useEffect(() => {
    if (!bundle || !currentDomainKey) return;
    draggedPositionsRef.current.clear();
    pendingExpandOriginsRef.current.clear();
    prevNodePositionsRef.current.clear();
    setCollapsedState((prev) =>
      prev.domainKey === currentDomainKey
        ? prev
        : { domainKey: currentDomainKey, ids: collapsedIds },
    );
  }, [bundle, collapsedIds, currentDomainKey]);

  useEffect(() => {
    if (diffEntries.length === 0 || !currentDomainKey) return;
    if (!initialLens) {
      setActiveLens('entity');
    }
    setCollapsedState((prev) => {
      const base =
        prev.domainKey === currentDomainKey ? prev.ids : collapsedIds;
      return {
        domainKey: currentDomainKey,
        ids: unfoldPathsToTargetCodes(
          hierarchyForest,
          base,
          diffEntries.map((d) => d.code),
        ),
      };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [diffEntries, hierarchyForest, currentDomainKey]);

  const filteredTerms = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allTerms.filter((item) => {
      if (!showDeprecated && item.lifecycle_status === 'deprecated') {
        return false;
      }
      if (moduleFilter !== 'all' && item.module !== moduleFilter) {
        return false;
      }
      if (atlasModuleFilter !== 'all') {
        const assignedMods = atlasModuleLookup.termToModules.get(item.code) ?? [];
        if (!assignedMods.includes(atlasModuleFilter)) return false;
      }
      if (stageFilter !== 'all') {
        const stages = codeToStages.get(item.code) ?? [];
        if (!stages.includes(stageFilter)) return false;
      }
      if (!q) return true;
      if (item.code.toLowerCase().includes(q)) return true;
      if (item.name.toLowerCase().includes(q)) return true;
      if (item.definition.toLowerCase().includes(q)) return true;
      if ((item.module ?? '').toLowerCase().includes(q)) return true;
      if (item.why_needed.toLowerCase().includes(q)) return true;
      return (item.evidence ?? []).some((ev) => {
        const src = sourceMap.get(ev.source_id);
        return (
          (ev.quote ?? '').toLowerCase().includes(q) ||
          (ev.modeling_reason ?? '').toLowerCase().includes(q) ||
          (src?.title ?? '').toLowerCase().includes(q) ||
          (ev.doi ?? src?.doi ?? '').toLowerCase().includes(q)
        );
      });
    });
  }, [
    allTerms,
    atlasModuleFilter,
    atlasModuleLookup.termToModules,
    codeToStages,
    moduleFilter,
    searchQuery,
    showDeprecated,
    sourceMap,
    stageFilter,
  ]);

  const filteredEntities = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'entity' } => t.kind === 'entity',
      ),
    [filteredTerms],
  );
  const filteredRelations = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'relation' } => t.kind === 'relation',
      ),
    [filteredTerms],
  );
  const filteredProperties = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'attribute' } => t.kind === 'attribute',
      ),
    [filteredTerms],
  );
  const filteredParameters = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'parameter' } => t.kind === 'parameter',
      ),
    [filteredTerms],
  );

  const hasActiveFilter =
    Boolean(searchQuery.trim()) ||
    atlasModuleFilter !== 'all' ||
    stageFilter !== 'all' ||
    moduleFilter !== 'all';

  const filteredEntityCodeSet = useMemo(
    () => (hasActiveFilter ? new Set(filteredEntities.map((e) => e.code)) : null),
    [filteredEntities, hasActiveFilter],
  );

  const effectiveCollapsedIds = useMemo(() => {
    const q = searchQuery.trim();
    if (!q) return collapsedIds;
    const targets = filteredEntities.map((ent) => ent.code);
    return unfoldPathsToTargetCodes(hierarchyForest, collapsedIds, targets);
  }, [collapsedIds, filteredEntities, hierarchyForest, searchQuery]);

  const isAtL1 = useMemo(
    () => setsEqual(effectiveCollapsedIds, l1PresetSet),
    [effectiveCollapsedIds, l1PresetSet],
  );
  const isAtL2 = useMemo(
    () =>
      hierarchyForest.maxLevel >= 2 &&
      !setsEqual(l2PresetSet, fullPresetSet) &&
      setsEqual(effectiveCollapsedIds, l2PresetSet),
    [effectiveCollapsedIds, fullPresetSet, hierarchyForest.maxLevel, l2PresetSet],
  );
  const isAtFull = useMemo(
    () => setsEqual(effectiveCollapsedIds, fullPresetSet),
    [effectiveCollapsedIds, fullPresetSet],
  );

  const applyForestPreset = useCallback(
    (maxLevel: number) => {
      draggedPositionsRef.current.clear();
      pendingExpandOriginsRef.current.clear();
      setCollapsedState({
        domainKey: currentDomainKey,
        ids: buildCollapsedSetForPreset(hierarchyForest, maxLevel),
      });
      setFitRequestTick((v) => v + 1);
    },
    [currentDomainKey, hierarchyForest],
  );

  const handleExpandPropertiesChange = useCallback(
    (checked: boolean) => {
      setExpandProperties(checked);
      if (checked && hierarchyForest.useVirtualModuleL1 && isAtL1) {
        applyForestPreset(hierarchyForest.maxLevel);
      } else {
        setFitRequestTick((v) => v + 1);
      }
    },
    [applyForestPreset, hierarchyForest.maxLevel, hierarchyForest.useVirtualModuleL1, isAtL1],
  );

  const toggleCollapse = useCallback(
    (nodeId: string, ev?: React.MouseEvent) => {
      if (ev) ev.stopPropagation();
      const fNode = hierarchyForest.nodesById.get(nodeId);
      if (!fNode || fNode.childIds.length === 0) return;

      const now = performance.now();
      if (
        lastToggleAtRef.current.id === nodeId &&
        now - lastToggleAtRef.current.time < 180
      ) {
        return;
      }
      lastToggleAtRef.current = { id: nodeId, time: now };

      setCollapsedState((prev) => {
        const base =
          prev.domainKey === currentDomainKey ? prev.ids : collapsedIds;
        if (effectiveCollapsedIds.has(nodeId) || base.has(nodeId)) {
          const parentPos = prevNodePositionsRef.current.get(nodeId);
          if (parentPos) {
            for (const cid of fNode.childIds) {
              pendingExpandOriginsRef.current.set(cid, parentPos);
            }
          }
          return {
            domainKey: currentDomainKey,
            ids: expandForestNodeOneLayer(hierarchyForest, base, nodeId),
          };
        }
        return {
          domainKey: currentDomainKey,
          ids: collapseForestNodeSubtree(base, nodeId),
        };
      });
      if (nodeId.startsWith(VIRTUAL_MODULE_PREFIX)) {
        setFitRequestTick((v) => v + 1);
      }
    },
    [collapsedIds, currentDomainKey, effectiveCollapsedIds, hierarchyForest],
  );

  const handleSelectCodeWithAutoUnfold = useCallback(
    (code: string) => {
      if (!code) {
        setSelectionCleared(true);
        onSelectionCleared?.();
        return;
      }
      setSelectionCleared(false);
      const term = termByCode.get(code);
      if (term?.kind === 'entity') {
        setCollapsedState((prev) => {
          const base =
            prev.domainKey === currentDomainKey ? prev.ids : collapsedIds;
          return {
            domainKey: currentDomainKey,
            ids: unfoldPathsToTargetCodes(hierarchyForest, base, [code]),
          };
        });
      } else if (term?.kind === 'relation') {
        setOverlayRelations(true);
        if (activeLens === 'tree') {
          setActiveLens('entity');
        }
      }
      onSelectCode(code);
    },
    [
      activeLens,
      collapsedIds,
      currentDomainKey,
      hierarchyForest,
      onSelectCode,
      onSelectionCleared,
      termByCode,
    ],
  );

  const handleSelectCodeFromConceptTree = useCallback(
    (code: string) => {
      handleSelectCodeWithAutoUnfold(code);
      if (activeLens === 'tree' && termByCode.get(code)?.kind === 'entity') {
        setFocusedTreeRootCode(code);
      }
    },
    [activeLens, handleSelectCodeWithAutoUnfold, termByCode],
  );

  const handleClearSelection = useCallback(() => {
    setSelectionCleared(true);
    onSelectionCleared?.();
  }, [onSelectionCleared]);

  const filteredTermByCode = useMemo(() => {
    const map = new Map<string, UnifiedTermItem>();
    for (const item of filteredTerms) {
      map.set(item.code, item);
    }
    return map;
  }, [filteredTerms]);

  const activeTerm = useMemo<UnifiedTermItem | null>(() => {
    if (!bundle || filteredTerms.length === 0 || selectionCleared) return null;
    if (selectedCode) {
      const selected = termByCode.get(selectedCode);
      if (selected && filteredTermByCode.has(selectedCode)) {
        return selected;
      }

      // The inheritance tree keeps matching entities' ancestors visible even
      // when a module/search filter excludes the ancestor from filteredTerms.
      // Preserve selection for those visible cross-module cards so the card,
      // left entity list and inspector stay in sync.
      if (
        selected?.kind === 'entity' &&
        (filteredEntityCodeSet?.has(selectedCode) ||
          filteredEntities.some((entity) =>
            (yongxinIndex.ancestorsByCode.get(entity.code) ?? []).includes(selectedCode),
          ))
      ) {
        return selected;
      }
    }
    if (!hasActiveFilter && bundle.root_code && filteredTermByCode.has(bundle.root_code)) {
      return filteredTermByCode.get(bundle.root_code)!;
    }
    return filteredEntities[0] ?? filteredTerms[0] ?? null;
  }, [
    bundle,
    filteredEntities,
    filteredEntityCodeSet,
    filteredTermByCode,
    filteredTerms,
    hasActiveFilter,
    selectedCode,
    selectionCleared,
    termByCode,
    yongxinIndex.ancestorsByCode,
  ]);

  const activeOwnerEntityCode = useMemo<string | null>(() => {
    if (filteredTerms.length === 0) return null;
    if (activeTerm?.kind === 'entity' && yongxinIndex.entityByCode.has(activeTerm.code)) {
      lastOwnerEntityRef.current = activeTerm.code;
      return activeTerm.code;
    }
    if (activeTerm?.kind === 'attribute' || activeTerm?.kind === 'parameter') {
      const owners = yongxinIndex.ownersByAttrCode.get(activeTerm.code) ?? [];
      const validOwner = owners.find((d) => yongxinIndex.entityByCode.has(d));
      if (validOwner) {
        lastOwnerEntityRef.current = validOwner;
        return validOwner;
      }
    }
    if (
      lastOwnerEntityRef.current &&
      yongxinIndex.entityByCode.has(lastOwnerEntityRef.current)
    ) {
      return lastOwnerEntityRef.current;
    }
    return filteredEntities[0]?.code ?? null;
  }, [activeTerm, filteredEntities, filteredTerms.length, yongxinIndex]);

  const { entityTreeRows, hasChildEntities } = useMemo(
    () =>
      buildAtlasEntityTreeRows({
        bundle,
        hierarchyForest,
        filteredEntities,
        effectiveCollapsedIds,
        hasActiveFilter,
        showDeprecated,
      }),
    [
      bundle,
      effectiveCollapsedIds,
      filteredEntities,
      hasActiveFilter,
      hierarchyForest,
      showDeprecated,
    ],
  );

  const g6Graph = useMemo<AtlasG6GraphResult>(() => {
    void draggedVersion;
    return buildAtlasCeladonEntityGraph({
      bundle,
      index: yongxinIndex,
      filteredEntities,
      activeTerm,
      expandProperties,
      overlayRelations,
      showDeprecated,
      showAllLabels,
      diffOpByCode,
      forest: hierarchyForest,
      collapsedIds: effectiveCollapsedIds,
      draggedPositions: draggedPositionsRef.current,
      termToPrimary: atlasModuleLookup.termToPrimary,
    });
  }, [
    activeTerm,
    atlasModuleLookup.termToPrimary,
    bundle,
    diffOpByCode,
    draggedVersion,
    effectiveCollapsedIds,
    expandProperties,
    filteredEntities,
    hierarchyForest,
    overlayRelations,
    showAllLabels,
    showDeprecated,
    yongxinIndex,
  ]);

  const fitTriggerKey = useMemo(() => {
    return `${domainId}::${selectedVersion}::entity::${atlasModuleFilter}::${stageFilter}::${moduleFilter}::${showAllLabels ? 'all-lbl' : 'auto-lbl'}::${fitRequestTick}`;
  }, [
    atlasModuleFilter,
    domainId,
    fitRequestTick,
    moduleFilter,
    selectedVersion,
    showAllLabels,
    stageFilter,
  ]);

  const isG6Lens = active && Boolean(bundle) && activeLens === 'entity';
  const handleDraggedPositionsChanged = useCallback(() => {
    setDraggedVersion((v) => v + 1);
  }, []);

  const { chartHostRef, handleZoomIn, handleZoomOut } = useAtlasG6Controller({
    isG6Lens,
    g6Graph,
    fitTriggerKey,
    termByCode,
    onSelectCode: handleSelectCodeWithAutoUnfold,
    onClearSelection: handleClearSelection,
    onToggleCollapse: toggleCollapse,
    prevNodePositionsRef,
    pendingExpandOriginsRef,
    draggedPositionsRef,
    onDraggedPositionsChanged: handleDraggedPositionsChanged,
  });

  const handleFitView = useCallback(() => {
    draggedPositionsRef.current.clear();
    pendingExpandOriginsRef.current.clear();
    setDraggedVersion((v) => v + 1);
    setFitRequestTick((v) => v + 1);
  }, []);

  const activeStages: ProcessStageId[] = activeTerm
    ? ((codeToStages.get(activeTerm.code) ?? []) as ProcessStageId[])
    : [];
  const activeAtlasModules: AtlasModuleId[] = activeTerm
    ? atlasModuleLookup.termToModules.get(activeTerm.code) ?? []
    : [];
  const activePrimaryAtlasModule: AtlasModuleId | null = activeTerm
    ? atlasModuleLookup.termToPrimary.get(activeTerm.code) ?? activeAtlasModules[0] ?? null
    : null;
  const deprecatedCount = allTerms.filter(
    (t) => t.lifecycle_status === 'deprecated',
  ).length;

  return {
    activeLens,
    setActiveLens,
    searchQuery,
    setSearchQuery,
    moduleFilter,
    setModuleFilter,
    showDeprecated,
    setShowDeprecated,
    showAllLabels,
    setShowAllLabels,
    expandProperties,
    setExpandProperties: handleExpandPropertiesChange,
    overlayRelations,
    setOverlayRelations,
    sourceMap,
    allTerms,
    yongxinIndex,
    termByCode,
    diffOpByCode,
    modules,
    hierarchyForest,
    effectiveCollapsedIds,
    isAtL1,
    isAtL2,
    isAtFull,
    applyForestPreset,
    toggleCollapse,
    handleSelectCodeWithAutoUnfold,
    handleSelectCodeFromConceptTree,
    focusedTreeRootCode,
    setFocusedTreeRootCode,
    handleClearSelection,
    selectionCleared,
    filteredTerms,
    filteredEntities,
    filteredRelations,
    filteredProperties,
    filteredParameters,
    hasActiveFilter,
    filteredEntityCodeSet,
    activeTerm,
    activeOwnerEntityCode,
    entityTreeRows,
    hasChildEntities,
    g6Graph,
    chartHostRef,
    handleFitView,
    handleZoomIn,
    handleZoomOut,
    activeStages,
    activeAtlasModules,
    activePrimaryAtlasModule,
    effectiveAtlasModuleCounts: atlasModuleLookup.moduleCounts,
    deprecatedCount,
  };
}
