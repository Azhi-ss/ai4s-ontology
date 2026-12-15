import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  LiteratureOpenRequest,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  SourceRecord,
  StageFilterId,
  UnifiedTermItem,
} from '../types/ontology';
import { AtlasConceptTreePane } from './atlas/AtlasConceptTreePane';
import { AtlasStudioStagePane } from './atlas/AtlasStudioStagePane';
import { AtlasTermInspector } from './atlas/AtlasTermInspector';
import { AtlasTopToolbar } from './atlas/AtlasTopToolbar';
import {
  buildAtlasEntityTreeRows,
  buildCodeToStagesMap,
  setsEqual,
} from './atlas/atlasTreeRowsHelper';
import { useAtlasG6Controller } from './atlas/useAtlasG6Controller';
import {
  buildAtlasCapsuleGraph,
  buildAtlasCeladonEntityGraph,
  buildYongxinOntologyIndex,
  type AtlasG6GraphResult,
  type AtlasLensMode,
} from './atlasG6GraphBuilder';
import {
  buildCollapsedSetForPreset,
  buildHierarchyForest,
  collapseForestNodeSubtree,
  expandForestNodeOneLayer,
  unfoldPathsToTargetCodes,
} from './atlasHierarchyFolding';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';

interface AtlasCanvasProps {
  bundle: OntologyBundle | null;
  domainId: string;
  selectedVersion: string;
  gapCount: number;
  stageAssignments: Record<string, string[]>;
  stageCounts: Record<string, number>;
  stageFilter: StageFilterId;
  onStageFilterChange: (stage: StageFilterId) => void;
  selectedCode: string | null;
  onSelectCode: (code: string) => void;
  onProposeFromNode: (term: UnifiedTermItem, stages: ProcessStageId[]) => void;
  onAskFromNode?: (term: UnifiedTermItem) => void;
  onOpenGapDrawer: () => void;
  onOpenDomainRules: () => void;
  diffEntries?: PatchEntry[];
  diffTitle?: string | null;
  onClearDiffPreview?: () => void;
  loading: boolean;
  error: string | null;
}

export const AtlasCanvas: React.FC<AtlasCanvasProps> = ({
  bundle,
  domainId,
  selectedVersion,
  gapCount,
  stageAssignments,
  stageCounts,
  stageFilter,
  onStageFilterChange,
  selectedCode,
  onSelectCode,
  onProposeFromNode,
  onAskFromNode,
  onOpenGapDrawer,
  onOpenDomainRules,
  diffEntries = [],
  diffTitle = null,
  onClearDiffPreview,
  loading,
  error,
}) => {
  const [activeLens, setActiveLens] = useState<AtlasLensMode>(() =>
    diffEntries.length > 0 ? 'entity' : 'tree',
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [moduleFilter, setModuleFilter] = useState<string>('all');
  const [relFilter, setRelFilter] = useState<string>('all');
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
  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const prevNodePositionsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const pendingExpandOriginsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const draggedPositionsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const lastToggleAtRef = useRef<{ id: string; time: number }>({ id: '', time: 0 });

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
    setRelFilter('all');
  }, [domainId]);

  const hierarchyForest = useMemo(() => {
    const ents = (bundle?.entity_types ?? []).filter((e) =>
      showDeprecated ? true : e.lifecycle_status !== 'deprecated',
    );
    return buildHierarchyForest(
      ents,
      bundle?.domain_name || bundle?.domain_id || '核心模块',
    );
  }, [bundle, showDeprecated]);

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
    ? `${bundle.domain_id}::${bundle.version}`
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
    setActiveLens('entity');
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
    Boolean(searchQuery.trim()) || stageFilter !== 'all' || moduleFilter !== 'all';

  const filteredEntityCodeSet = useMemo(
    () => (hasActiveFilter ? new Set(filteredEntities.map((e) => e.code)) : null),
    [filteredEntities, hasActiveFilter],
  );

  const effectiveCollapsedIds = useMemo(() => {
    const q = searchQuery.trim();
    if (!q && diffEntries.length === 0) return collapsedIds;
    const targets: string[] = [];
    if (q) {
      for (const ent of filteredEntities) targets.push(ent.code);
    }
    for (const d of diffEntries) targets.push(d.code);
    return unfoldPathsToTargetCodes(hierarchyForest, collapsedIds, targets);
  }, [collapsedIds, diffEntries, filteredEntities, hierarchyForest, searchQuery]);

  const isAtL1 = useMemo(
    () => setsEqual(effectiveCollapsedIds, l1PresetSet),
    [effectiveCollapsedIds, l1PresetSet],
  );
  const isAtL2 = useMemo(
    () =>
      hierarchyForest.maxLevel >= 2 &&
      setsEqual(effectiveCollapsedIds, l2PresetSet),
    [effectiveCollapsedIds, hierarchyForest.maxLevel, l2PresetSet],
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
    },
    [currentDomainKey, hierarchyForest],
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
    },
    [collapsedIds, currentDomainKey, effectiveCollapsedIds, hierarchyForest],
  );

  const handleSelectCodeWithAutoUnfold = useCallback(
    (code: string) => {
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
        if (relFilter !== 'all' && !yongxinIndex.relationByCode.has(relFilter)) {
          setRelFilter('all');
        }
      } else if (term?.kind === 'relation') {
        setRelFilter(term.code);
        if (activeLens === 'tree') {
          setActiveLens('connections');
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
      relFilter,
      termByCode,
      yongxinIndex.relationByCode,
    ],
  );

  const activeTerm = useMemo<UnifiedTermItem | null>(() => {
    if (!bundle) return null;
    if (selectedCode && termByCode.has(selectedCode)) {
      return termByCode.get(selectedCode)!;
    }
    if (bundle.root_code && termByCode.has(bundle.root_code)) {
      return termByCode.get(bundle.root_code)!;
    }
    return filteredEntities[0] ?? filteredTerms[0] ?? allTerms[0] ?? null;
  }, [allTerms, bundle, filteredEntities, filteredTerms, selectedCode, termByCode]);

  const activeOwnerEntityCode = useMemo<string | null>(() => {
    if (activeTerm?.kind === 'entity' && yongxinIndex.entityByCode.has(activeTerm.code)) {
      return activeTerm.code;
    }
    if (activeTerm?.kind === 'attribute' || activeTerm?.kind === 'parameter') {
      const owners = yongxinIndex.ownersByAttrCode.get(activeTerm.code) ?? [];
      const validOwner = owners.find((d) => yongxinIndex.entityByCode.has(d));
      if (validOwner) return validOwner;
    }
    return (
      filteredEntities[0]?.code ??
      yongxinIndex.roots[0] ??
      yongxinIndex.entities[0]?.code ??
      null
    );
  }, [activeTerm, filteredEntities, yongxinIndex]);

  const effectiveRelFilter = useMemo(() => {
    if (activeTerm?.kind === 'relation' && yongxinIndex.relationByCode.has(activeTerm.code)) {
      return activeTerm.code;
    }
    return relFilter;
  }, [activeTerm, relFilter, yongxinIndex.relationByCode]);

  const handleRelFilterChange = useCallback(
    (nextRel: string) => {
      setRelFilter(nextRel);
      if (nextRel !== 'all' && termByCode.has(nextRel)) {
        onSelectCode(nextRel);
      } else if (
        nextRel === 'all' &&
        activeOwnerEntityCode &&
        activeTerm?.kind === 'relation'
      ) {
        onSelectCode(activeOwnerEntityCode);
      }
    },
    [activeOwnerEntityCode, activeTerm?.kind, onSelectCode, termByCode],
  );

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
    if (activeLens === 'connections') {
      return buildAtlasCapsuleGraph({
        index: yongxinIndex,
        activeEntityCode:
          activeTerm?.kind === 'relation' ? null : activeOwnerEntityCode,
        relFilter: effectiveRelFilter,
        diffOpByCode,
      });
    }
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
    });
  }, [
    activeLens,
    activeOwnerEntityCode,
    activeTerm,
    bundle,
    diffOpByCode,
    draggedVersion,
    effectiveCollapsedIds,
    effectiveRelFilter,
    expandProperties,
    filteredEntities,
    hierarchyForest,
    overlayRelations,
    showAllLabels,
    showDeprecated,
    yongxinIndex,
  ]);

  // fitTriggerKey in 'entity' mode NEVER changes on expand/collapse/search/select -> 0.00px camera drift!
  const fitTriggerKey = useMemo(() => {
    if (activeLens === 'connections') {
      return `${domainId}::${selectedVersion}::connections::${activeOwnerEntityCode ?? ''}::${effectiveRelFilter}::${fitRequestTick}`;
    }
    return `${domainId}::${selectedVersion}::entity::${stageFilter}::${moduleFilter}::${fitRequestTick}`;
  }, [
    activeLens,
    activeOwnerEntityCode,
    domainId,
    effectiveRelFilter,
    fitRequestTick,
    moduleFilter,
    selectedVersion,
    stageFilter,
  ]);

  const isG6Lens = activeLens === 'connections' || activeLens === 'entity';
  const handleDraggedPositionsChanged = useCallback(() => {
    setDraggedVersion((v) => v + 1);
  }, []);

  const chartHostRef = useAtlasG6Controller({
    isG6Lens,
    g6Graph,
    fitTriggerKey,
    termByCode,
    onSelectCode: handleSelectCodeWithAutoUnfold,
    onToggleCollapse: toggleCollapse,
    prevNodePositionsRef,
    pendingExpandOriginsRef,
    draggedPositionsRef,
    onDraggedPositionsChanged: handleDraggedPositionsChanged,
  });

  const handleFitView = useCallback(() => {
    setFitRequestTick((v) => v + 1);
  }, []);

  if (loading && !bundle) {
    return (
      <section className="panel" aria-busy="true">
        <p className="secondary-text">正在加载本体图谱与文献依据…</p>
      </section>
    );
  }

  if (error && !bundle) {
    return (
      <section className="panel" role="alert">
        <p style={{ color: 'var(--danger)' }}>{error}</p>
      </section>
    );
  }

  if (!bundle) {
    return null;
  }

  const activeStages = activeTerm ? codeToStages.get(activeTerm.code) ?? [] : [];
  const deprecatedCount = allTerms.filter(
    (t) => t.lifecycle_status === 'deprecated',
  ).length;

  return (
    <section
      className="panel panel-flush atlas-scholarly-surface"
      aria-label="本体图谱与证据工作区"
    >
      <AtlasTopToolbar
        domainId={domainId}
        selectedVersion={selectedVersion}
        searchQuery={searchQuery}
        onSearchQueryChange={setSearchQuery}
        stageFilter={stageFilter}
        onStageFilterChange={onStageFilterChange}
        allTermsCount={allTerms.length}
        stageCounts={stageCounts}
        modules={modules}
        moduleFilter={moduleFilter}
        onModuleFilterChange={setModuleFilter}
        showDeprecated={showDeprecated}
        onShowDeprecatedChange={setShowDeprecated}
        deprecatedCount={deprecatedCount}
        gapCount={gapCount}
        onOpenGapDrawer={onOpenGapDrawer}
        onOpenDomainRules={onOpenDomainRules}
        diffEntries={diffEntries}
        diffTitle={diffTitle}
        onClearDiffPreview={onClearDiffPreview}
      />

      {/* Three Continuous Columns */}
      <div className="atlas-grid">
        <AtlasConceptTreePane
          allTermsCount={allTerms.length}
          filteredTermsCount={filteredTerms.length}
          filteredEntitiesCount={filteredEntities.length}
          entityTreeRows={entityTreeRows}
          filteredRelations={filteredRelations}
          filteredProperties={filteredProperties}
          filteredParameters={filteredParameters}
          activeCode={activeTerm?.code ?? null}
          hasChildEntities={hasChildEntities}
          collapsedCodes={effectiveCollapsedIds}
          searchQuery={searchQuery}
          stageFilter={stageFilter}
          onSelectCode={handleSelectCodeWithAutoUnfold}
          onToggleCollapse={toggleCollapse}
        />

        <AtlasStudioStagePane
          activeLens={activeLens}
          onChangeLens={setActiveLens}
          filteredEntitiesCount={filteredEntities.length}
          yongxinIndex={yongxinIndex}
          activeTerm={activeTerm}
          activeOwnerEntityCode={activeOwnerEntityCode}
          filteredEntityCodeSet={filteredEntityCodeSet}
          hasActiveFilter={hasActiveFilter}
          diffOpByCode={diffOpByCode}
          effectiveRelFilter={effectiveRelFilter}
          onRelFilterChange={handleRelFilterChange}
          hierarchyForest={hierarchyForest}
          isAtL1={isAtL1}
          isAtL2={isAtL2}
          isAtFull={isAtFull}
          onApplyPreset={applyForestPreset}
          overlayRelations={overlayRelations}
          onOverlayRelationsChange={setOverlayRelations}
          expandProperties={expandProperties}
          onExpandPropertiesChange={setExpandProperties}
          showAllLabels={showAllLabels}
          onShowAllLabelsChange={setShowAllLabels}
          onFitView={handleFitView}
          onSelectCodeWithAutoUnfold={handleSelectCodeWithAutoUnfold}
          g6Graph={g6Graph}
          chartHostRef={chartHostRef}
        />

        <AtlasTermInspector
          bundle={bundle}
          domainId={domainId}
          activeTerm={activeTerm}
          activeStages={activeStages}
          termByCode={termByCode}
          sourceMap={sourceMap}
          onSelectCode={handleSelectCodeWithAutoUnfold}
          onProposeFromNode={onProposeFromNode}
          onAskFromNode={onAskFromNode}
          onOpenLiterature={setLitRequest}
        />
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={bundle.domain_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
