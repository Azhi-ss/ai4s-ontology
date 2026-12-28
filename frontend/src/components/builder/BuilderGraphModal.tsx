import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChromeIconButton, CloseModalIcon } from '../common/ChromeIconButtons';
import type {
  ExtractionSessionDetail,
  ExtractionSessionPrivateDraft,
  LiteratureOpenRequest,
  PatchEntry,
} from '../../types/ontology';
import { AtlasStudioStagePane } from '../atlas/AtlasStudioStagePane';
import { AtlasTermInspector } from '../atlas/AtlasTermInspector';
import { useAtlasFullscreen } from '../atlas/useAtlasFullscreen';
import {
  filterBundleAndPatchByExcludedCodes,
  useAtlasStageModel,
} from '../atlas/useAtlasStageModel';
import { BuilderLayeredReviewTable } from './BuilderLayeredReviewTable';
import type {
  BuilderReviewTarget,
  BuilderTreeHierarchyModel,
} from './builderTreeHierarchy';

interface BuilderGraphModalProps {
  open: boolean;
  activeSession: ExtractionSessionDetail | null;
  privateDraft: ExtractionSessionPrivateDraft;
  hierarchy: BuilderTreeHierarchyModel;
  addedEntries: PatchEntry[];
  selectedAddedCount: number;
  excludedSet: Set<string>;
  reviewTarget: BuilderReviewTarget;
  hasOpenLiteratureDrawer: boolean;
  onClose: () => void;
  onChangeReviewTarget: (target: BuilderReviewTarget) => void;
  onToggleExcludedCode: (code: string, includeTerm: boolean) => void;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
}

export const BuilderGraphModal: React.FC<BuilderGraphModalProps> = ({
  open,
  activeSession,
  privateDraft,
  hierarchy,
  addedEntries,
  selectedAddedCount,
  excludedSet,
  reviewTarget,
  hasOpenLiteratureDrawer,
  onClose,
  onChangeReviewTarget,
  onToggleExcludedCode,
  onOpenLiterature,
}) => {
  const [modalView, setModalView] = useState<'graph' | 'table'>('graph');
  const [selectedNodeCode, setSelectedNodeCode] = useState<string | null>(null);
  const [fullscreenInspectorOpen, setFullscreenInspectorOpen] = useState(false);
  const isFullscreenRef = useRef(false);

  useEffect(() => {
    if (!open) return;
    setModalView('graph');
  }, [open]);

  const { bundle: filteredBundle, patchEntries: filteredPatch } = useMemo(
    () =>
      filterBundleAndPatchByExcludedCodes(
        privateDraft.merged_bundle,
        privateDraft.patch.entries,
        excludedSet,
      ),
    [excludedSet, privateDraft.merged_bundle, privateDraft.patch.entries],
  );

  useEffect(() => {
    if (!open) return;
    if (!selectedNodeCode || excludedSet.has(selectedNodeCode)) {
      const firstRoot =
        hierarchy.levels[0]?.rows.find((r) => !excludedSet.has(r.code))?.code ??
        hierarchy.levels[0]?.rows[0]?.code ??
        addedEntries[0]?.code ??
        null;
      setSelectedNodeCode(firstRoot);
    }
  }, [open, hierarchy, addedEntries, excludedSet, selectedNodeCode]);

  const domainId =
    activeSession?.domain_id ||
    privateDraft.merged_bundle.domain_id ||
    'pending_cold_start';

  const handleSelectNodeFromStage = useCallback((code: string) => {
    setSelectedNodeCode(code);
    if (isFullscreenRef.current) {
      setFullscreenInspectorOpen(true);
    }
  }, []);

  const handleSelectionClearedFromStage = useCallback(() => {
    if (isFullscreenRef.current) {
      setFullscreenInspectorOpen(false);
    }
  }, []);

  const stage = useAtlasStageModel({
    bundle: open ? filteredBundle : null,
    domainId,
    selectedVersion: filteredBundle.version || 'draft',
    selectedCode: selectedNodeCode,
    onSelectCode: handleSelectNodeFromStage,
    onSelectionCleared: handleSelectionClearedFromStage,
    diffEntries: filteredPatch,
    initialLens: 'entity',
    active: open && modalView === 'graph',
  });

  const handleResetFullscreenInspector = useCallback(() => {
    setFullscreenInspectorOpen(false);
  }, []);

  const fullscreen = useAtlasFullscreen({
    enabled: open && modalView === 'graph',
    showAllLabels: stage.showAllLabels,
    onShowAllLabelsChange: stage.setShowAllLabels,
    onRequestFitView: stage.handleFitView,
    hasOpenSubLayer: hasOpenLiteratureDrawer,
    onAfterEnter: handleResetFullscreenInspector,
    onAfterExit: handleResetFullscreenInspector,
  });

  isFullscreenRef.current = fullscreen.isFullscreen;

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !hasOpenLiteratureDrawer && !fullscreen.isFullscreen) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, hasOpenLiteratureDrawer, fullscreen.isFullscreen, onClose]);

  const draftStatusBanner = useMemo(() => {
    if (!stage.activeTerm) return null;
    const code = stage.activeTerm.code;
    const diffOp = stage.diffOpByCode.get(code);
    const entRow = hierarchy.entityByCode.get(code);
    const nonEntRow = hierarchy.nonEntityByCode.get(code);
    const g11Notes = entRow?.g11Notes ?? nonEntRow?.g11Notes ?? [];
    const origin = entRow?.origin ?? nonEntRow?.origin;

    const statusBadge =
      diffOp === 'add' || origin === 'added' ? (
        <span className="tag tag-success">本次新增</span>
      ) : diffOp === 'modify' ? (
        <span className="tag tag-warning">本次修改</span>
      ) : diffOp === 'deprecate' ? (
        <span className="tag tag-error">本次废弃</span>
      ) : (
        <span className="tag">基线已有</span>
      );

    return (
      <div className="stack-xs" data-testid="builder-modal-draft-status">
        <div className="row-wrap">
          {entRow && (
            <span className="layered-level-badge">L{entRow.depth} 实体</span>
          )}
          {statusBadge}
        </div>
        {g11Notes.map((note, idx) => (
          <div key={idx} className="layered-review-note is-warning">
            <strong>G11 复核标注：</strong>
            <span className="wrap-anywhere">{note}</span>
          </div>
        ))}
      </div>
    );
  }, [hierarchy, stage.activeTerm, stage.diffOpByCode]);

  if (!open) return null;

  const domainLabel =
    activeSession?.domain_name ||
    privateDraft.merged_bundle.domain_name ||
    activeSession?.domain_id ||
    '当前领域草稿';

  const modalInspectorElement = (
    <AtlasTermInspector
      bundle={filteredBundle}
      domainId={domainId}
      sessionId={activeSession?.session_id}
      draftStatusBanner={draftStatusBanner}
      activeTerm={stage.activeTerm}
      activeStages={stage.activeStages}
      termByCode={stage.termByCode}
      sourceMap={stage.sourceMap}
      onSelectCode={stage.handleSelectCodeWithAutoUnfold}
      onOpenLiterature={onOpenLiterature}
      hasFilteredTerms={stage.filteredTerms.length > 0}
    />
  );

  return (
    <div
      className="modal-backdrop builder-wide-modal-backdrop"
      data-testid="builder-graph-modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="builder-wide-modal atlas-scholarly-surface"
        data-testid="builder-graph-modal"
        role="dialog"
        aria-modal="true"
        aria-label="私有草稿大图与宽屏逐层审核"
      >
        {/* Top Modal Header */}
        <div className="builder-wide-modal-header">
          <div className="row-wrap">
            <strong>{domainLabel} · 草稿全景图与逐层审核</strong>
            <span className="tag tag-success">
              已选新增 +{selectedAddedCount} / {addedEntries.length} 项
            </span>
            <span className="meta-text">
              根树 {privateDraft.tree_summary.root_count} 棵 · 均深{' '}
              {privateDraft.tree_summary.avg_depth} · 最大深度 L
              {privateDraft.tree_summary.max_depth}
            </span>
          </div>

          <div className="row-wrap">
            <div
              className="builder-view-segment"
              role="group"
              aria-label="宽屏弹窗工作视图"
            >
              <button
                type="button"
                className={modalView === 'graph' ? 'is-selected' : ''}
                data-testid="btn-modal-view-graph"
                aria-pressed={modalView === 'graph'}
                onClick={() => setModalView('graph')}
              >
                交互图谱
              </button>
              <button
                type="button"
                className={modalView === 'table' ? 'is-selected' : ''}
                data-testid="btn-modal-view-table"
                aria-pressed={modalView === 'table'}
                onClick={() => setModalView('table')}
              >
                宽屏逐层审核表 ({addedEntries.length})
              </button>
            </div>

            <ChromeIconButton
              data-testid="btn-close-builder-graph-modal"
              label="关闭宽屏图谱弹窗 (Esc)"
              icon={<CloseModalIcon size={17} />}
              onClick={onClose}
            />
          </div>
        </div>

        {modalView === 'graph' ? (
          <div className="builder-wide-modal-stage">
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
              canvasTestId="builder-modal-graph-canvas"
              isFullscreen={fullscreen.isFullscreen}
              onToggleFullscreen={fullscreen.toggleFullscreen}
              fullscreenInspectorOpen={fullscreenInspectorOpen}
              onToggleFullscreenInspector={() =>
                setFullscreenInspectorOpen((prev) => !prev)
              }
              fullscreenInspector={modalInspectorElement}
            />

            {!fullscreen.isFullscreen && modalInspectorElement}
          </div>
        ) : (
          <div className="builder-wide-modal-table-body">
            <BuilderLayeredReviewTable
              activeSession={activeSession}
              hierarchy={hierarchy}
              excludedSet={excludedSet}
              reviewTarget={reviewTarget}
              wideMode
              onChangeReviewTarget={onChangeReviewTarget}
              onToggleExcludedCode={onToggleExcludedCode}
              onOpenLiterature={onOpenLiterature}
            />
          </div>
        )}
      </div>
    </div>
  );
};
