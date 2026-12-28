import React, { useCallback, useEffect, useRef, useState } from 'react';
import type {
  AtlasModuleFilterId,
  AtlasModuleId,
  LiteratureOpenRequest,
  ModuleMaturityItem,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  StageFilterId,
  UnifiedTermItem,
} from '../types/ontology';
import { AtlasConceptTreePane } from './atlas/AtlasConceptTreePane';
import { AtlasStudioStagePane } from './atlas/AtlasStudioStagePane';
import { AtlasTermInspector } from './atlas/AtlasTermInspector';
import { AtlasTopToolbar } from './atlas/AtlasTopToolbar';
import { useAtlasFullscreen } from './atlas/useAtlasFullscreen';
import { useAtlasStageModel } from './atlas/useAtlasStageModel';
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
  atlasModuleAssignments?: Record<string, AtlasModuleId[]>;
  atlasPrimaryModule?: Record<string, AtlasModuleId>;
  atlasModuleCounts?: Record<string, number>;
  moduleMaturity?: ModuleMaturityItem[];
  crossModuleEdgeCount?: number;
  atlasModuleFilter?: AtlasModuleFilterId;
  onAtlasModuleFilterChange?: (mod: AtlasModuleFilterId) => void;
  onExpandModuleInBuilder?: (mod: AtlasModuleId) => void;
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
  stageFilter,
  atlasModuleAssignments,
  atlasPrimaryModule,
  atlasModuleCounts,
  moduleMaturity,
  crossModuleEdgeCount,
  atlasModuleFilter,
  onAtlasModuleFilterChange,
  onExpandModuleInBuilder,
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
  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);
  const [showTreeCol, setShowTreeCol] = useState(true);
  const [showInspectorCol, setShowInspectorCol] = useState(true);
  const [fullscreenInspectorOpen, setFullscreenInspectorOpen] = useState(false);
  const [internalModuleFilter, setInternalModuleFilter] =
    useState<AtlasModuleFilterId>('all');
  const isFullscreenRef = useRef(false);

  useEffect(() => {
    setInternalModuleFilter('all');
  }, [domainId]);

  const effectiveModuleFilter: AtlasModuleFilterId =
    atlasModuleFilter ?? internalModuleFilter;

  const handleModuleFilterChange = (mod: AtlasModuleFilterId) => {
    if (onAtlasModuleFilterChange) {
      onAtlasModuleFilterChange(mod);
    } else {
      setInternalModuleFilter(mod);
    }
  };

  const handleSelectCodeFromStage = useCallback(
    (code: string) => {
      onSelectCode(code);
      if (isFullscreenRef.current) {
        setFullscreenInspectorOpen(true);
      }
    },
    [onSelectCode],
  );

  const handleSelectionClearedFromStage = useCallback(() => {
    if (isFullscreenRef.current) {
      setFullscreenInspectorOpen(false);
    }
  }, []);

  const stage = useAtlasStageModel({
    bundle,
    domainId,
    selectedVersion,
    stageAssignments,
    stageFilter,
    atlasModuleAssignments,
    atlasPrimaryModule,
    atlasModuleCounts,
    atlasModuleFilter: effectiveModuleFilter,
    selectedCode,
    onSelectCode: handleSelectCodeFromStage,
    onSelectionCleared: handleSelectionClearedFromStage,
    diffEntries,
  });

  const handleAfterEnterFullscreen = useCallback(() => {
    setFullscreenInspectorOpen(false);
  }, []);

  const handleAfterExitFullscreen = useCallback(() => {
    setFullscreenInspectorOpen(false);
  }, []);

  const fullscreen = useAtlasFullscreen({
    showAllLabels: stage.showAllLabels,
    onShowAllLabelsChange: stage.setShowAllLabels,
    onRequestFitView: stage.handleFitView,
    hasOpenSubLayer: Boolean(litRequest),
    onAfterEnter: handleAfterEnterFullscreen,
    onAfterExit: handleAfterExitFullscreen,
  });

  isFullscreenRef.current = fullscreen.isFullscreen;

  const handleProposeFromInspector = useCallback(
    (term: UnifiedTermItem, stages: ProcessStageId[]) => {
      fullscreen.exitFullscreen();
      onProposeFromNode(term, stages);
    },
    [fullscreen, onProposeFromNode],
  );

  const handleAskFromInspector = useCallback(
    (term: UnifiedTermItem) => {
      if (!onAskFromNode) return;
      fullscreen.exitFullscreen();
      onAskFromNode(term);
    },
    [fullscreen, onAskFromNode],
  );

  if (loading && !bundle) {
    return (
      <section
        className="atlas-workspace-shell atlas-scholarly-surface"
        style={{ padding: '16px' }}
        aria-busy="true"
      >
        <p className="meta-text">正在加载本体图谱与文献依据…</p>
      </section>
    );
  }

  if (error && !bundle) {
    return (
      <section
        className="atlas-workspace-shell atlas-scholarly-surface"
        style={{ padding: '16px' }}
        role="alert"
      >
        <p style={{ color: 'var(--danger)' }}>{error}</p>
      </section>
    );
  }

  if (!bundle) {
    return null;
  }

  const inspectorElement = (
    <AtlasTermInspector
      bundle={bundle}
      domainId={domainId}
      activeTerm={stage.activeTerm}
      activeStages={stage.activeStages}
      primaryAtlasModule={stage.activePrimaryAtlasModule}
      assignedAtlasModules={stage.activeAtlasModules}
      moduleMaturity={moduleMaturity}
      termByCode={stage.termByCode}
      sourceMap={stage.sourceMap}
      onSelectCode={stage.handleSelectCodeWithAutoUnfold}
      onProposeFromNode={handleProposeFromInspector}
      onAskFromNode={onAskFromNode ? handleAskFromInspector : undefined}
      onOpenLiterature={setLitRequest}
      hasFilteredTerms={stage.filteredTerms.length > 0}
    />
  );

  return (
    <section
      className="atlas-workspace-shell atlas-scholarly-surface"
      aria-label="本体图谱与证据工作区"
    >
      <AtlasTopToolbar
        domainId={domainId}
        selectedVersion={selectedVersion}
        searchQuery={stage.searchQuery}
        onSearchQueryChange={stage.setSearchQuery}
        atlasModuleFilter={effectiveModuleFilter}
        onAtlasModuleFilterChange={handleModuleFilterChange}
        allTermsCount={stage.allTerms.length}
        atlasModuleCounts={stage.effectiveAtlasModuleCounts}
        moduleMaturity={moduleMaturity}
        crossModuleEdgeCount={crossModuleEdgeCount}
        onExpandModuleInBuilder={onExpandModuleInBuilder}
        modules={stage.modules}
        moduleFilter={stage.moduleFilter}
        onModuleFilterChange={stage.setModuleFilter}
        showDeprecated={stage.showDeprecated}
        onShowDeprecatedChange={stage.setShowDeprecated}
        deprecatedCount={stage.deprecatedCount}
        gapCount={gapCount}
        showTreeCol={showTreeCol}
        showInspectorCol={showInspectorCol}
        onToggleTreeCol={() => setShowTreeCol((prev) => !prev)}
        onToggleInspectorCol={() => setShowInspectorCol((prev) => !prev)}
        onOpenGapDrawer={onOpenGapDrawer}
        onOpenDomainRules={onOpenDomainRules}
        diffEntries={diffEntries}
        diffTitle={diffTitle}
        onClearDiffPreview={onClearDiffPreview}
      />

      {/* Three Continuous Columns (left tree & right inspector independently collapsible) */}
      <div
        className={`atlas-grid ${showTreeCol ? '' : 'no-tree'} ${
          showInspectorCol ? '' : 'no-inspector'
        }`.trim()}
      >
        {showTreeCol && (
          <AtlasConceptTreePane
            allTermsCount={stage.allTerms.length}
            filteredTermsCount={stage.filteredTerms.length}
            filteredEntitiesCount={stage.filteredEntities.length}
            entityTreeRows={stage.entityTreeRows}
            filteredRelations={stage.filteredRelations}
            filteredProperties={stage.filteredProperties}
            filteredParameters={stage.filteredParameters}
            activeCode={stage.activeTerm?.code ?? null}
            hasChildEntities={stage.hasChildEntities}
            collapsedCodes={stage.effectiveCollapsedIds}
            searchQuery={stage.searchQuery}
            stageFilter={stageFilter}
            atlasModuleFilter={effectiveModuleFilter}
            onSelectCode={stage.handleSelectCodeFromConceptTree}
            onToggleCollapse={stage.toggleCollapse}
          />
        )}

        <AtlasStudioStagePane
          activeLens={stage.activeLens}
          onChangeLens={stage.setActiveLens}
          filteredEntitiesCount={stage.filteredEntities.length}
          yongxinIndex={stage.yongxinIndex}
          activeTerm={stage.activeTerm}
          activeOwnerEntityCode={stage.activeOwnerEntityCode}
          focusedTreeRootCode={stage.focusedTreeRootCode}
          onFocusTreeRootChange={stage.setFocusedTreeRootCode}
          filteredEntityCodeSet={stage.filteredEntityCodeSet}
          hasActiveFilter={stage.hasActiveFilter}
          diffOpByCode={stage.diffOpByCode}
          hierarchyForest={stage.hierarchyForest}
          isAtL1={stage.isAtL1}
          isAtL2={stage.isAtL2}
          isAtFull={stage.isAtFull}
          onApplyPreset={stage.applyForestPreset}
          overlayRelations={stage.overlayRelations}
          onOverlayRelationsChange={stage.setOverlayRelations}
          expandProperties={stage.expandProperties}
          onExpandPropertiesChange={stage.setExpandProperties}
          showAllLabels={stage.showAllLabels}
          onShowAllLabelsChange={fullscreen.handleShowAllLabelsChange}
          onFitView={stage.handleFitView}
          onZoomIn={stage.handleZoomIn}
          onZoomOut={stage.handleZoomOut}
          onSelectCodeWithAutoUnfold={stage.handleSelectCodeWithAutoUnfold}
          onClearSelection={stage.handleClearSelection}
          g6Graph={stage.g6Graph}
          chartHostRef={stage.chartHostRef}
          isFullscreen={fullscreen.isFullscreen}
          onToggleFullscreen={fullscreen.toggleFullscreen}
          fullscreenInspectorOpen={fullscreenInspectorOpen}
          onToggleFullscreenInspector={() =>
            setFullscreenInspectorOpen((prev) => !prev)
          }
          fullscreenInspector={inspectorElement}
        />

        {!fullscreen.isFullscreen && showInspectorCol && inspectorElement}
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={bundle.domain_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
