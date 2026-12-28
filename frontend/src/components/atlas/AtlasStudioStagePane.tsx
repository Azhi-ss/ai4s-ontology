import React from 'react';
import type { PatchEntry, UnifiedTermItem } from '../../types/ontology';
import {
  ChromeIconButton,
  CloseModalIcon,
  ExpandFullscreenIcon,
  FitCanvasIcon,
  ShrinkFullscreenIcon,
  SidebarRightIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from '../common/ChromeIconButtons';
import type {
  AtlasG6GraphResult,
  AtlasLensMode,
  YongxinOntologyIndex,
} from '../atlasG6GraphBuilder';
import type { HierarchyForest } from '../atlasHierarchyFolding';
import { AtlasOrthogonalTreeView } from './AtlasOrthogonalTreeView';

interface AtlasStudioStagePaneProps {
  activeLens: AtlasLensMode;
  onChangeLens: (lens: AtlasLensMode) => void;
  filteredEntitiesCount: number;
  yongxinIndex: YongxinOntologyIndex;
  activeTerm: UnifiedTermItem | null;
  activeOwnerEntityCode: string | null;
  focusedTreeRootCode?: string | null;
  onFocusTreeRootChange?: (code: string | null) => void;
  filteredEntityCodeSet: ReadonlySet<string> | null;
  hasActiveFilter: boolean;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
  hierarchyForest: HierarchyForest;
  isAtL1: boolean;
  isAtL2: boolean;
  isAtFull: boolean;
  onApplyPreset: (maxLevel: number) => void;
  overlayRelations: boolean;
  onOverlayRelationsChange: (checked: boolean) => void;
  expandProperties: boolean;
  onExpandPropertiesChange: (checked: boolean) => void;
  showAllLabels: boolean;
  onShowAllLabelsChange: (checked: boolean) => void;
  onFitView: () => void;
  onZoomIn?: () => void;
  onZoomOut?: () => void;
  onSelectCodeWithAutoUnfold: (code: string) => void;
  onClearSelection?: () => void;
  g6Graph: AtlasG6GraphResult;
  chartHostRef: React.RefObject<HTMLDivElement>;
  canvasTestId?: string;
  isFullscreen?: boolean;
  onToggleFullscreen?: () => void;
  fullscreenInspectorOpen?: boolean;
  onToggleFullscreenInspector?: () => void;
  fullscreenInspector?: React.ReactNode;
}

export const AtlasStudioStagePane: React.FC<AtlasStudioStagePaneProps> = ({
  activeLens,
  onChangeLens,
  filteredEntitiesCount,
  yongxinIndex,
  activeTerm,
  activeOwnerEntityCode,
  focusedTreeRootCode = null,
  onFocusTreeRootChange,
  filteredEntityCodeSet,
  hasActiveFilter,
  diffOpByCode,
  hierarchyForest,
  isAtL1,
  isAtL2,
  isAtFull,
  onApplyPreset,
  overlayRelations,
  onOverlayRelationsChange,
  expandProperties,
  onExpandPropertiesChange,
  showAllLabels,
  onShowAllLabelsChange,
  onFitView,
  onZoomIn,
  onZoomOut,
  onSelectCodeWithAutoUnfold,
  onClearSelection,
  g6Graph,
  chartHostRef,
  canvasTestId = 'atlas-echarts-canvas',
  isFullscreen = false,
  onToggleFullscreen,
  fullscreenInspectorOpen = false,
  onToggleFullscreenInspector,
  fullscreenInspector,
}) => {
  const isG6Lens = activeLens === 'entity';

  const fullscreenToggleBtn = onToggleFullscreen ? (
    <ChromeIconButton
      size="sm"
      data-testid="atlas-btn-fullscreen-toggle"
      active={isFullscreen}
      accentActive={isFullscreen}
      aria-pressed={isFullscreen}
      label={isFullscreen ? '退出全屏' : '全屏'}
      title={
        isFullscreen
          ? '退出全屏 (Esc)'
          : '全屏展开并显示全部标签 (Esc 退出)'
      }
      icon={
        isFullscreen ? (
          <ShrinkFullscreenIcon size={15} />
        ) : (
          <ExpandFullscreenIcon size={15} />
        )
      }
      onClick={onToggleFullscreen}
    />
  ) : null;

  return (
    <div
      className={`atlas-graph-panel${isFullscreen ? ' is-fullscreen' : ''}${
        isFullscreen && fullscreenInspectorOpen && fullscreenInspector
          ? ' has-fullscreen-inspector'
          : ''
      }`}
      data-testid="atlas-stage-panel"
      data-fullscreen={isFullscreen ? 'true' : 'false'}
    >
      <div className="atlas-stage-main-col">
        <div className="atlas-lens-header">
          <div className="atlas-lens-pills" role="tablist" aria-label="图谱观察切面">
            <button
              type="button"
              role="tab"
              data-testid="btn-atlas-lens-tree"
              className={`atlas-lens-pill${activeLens === 'tree' ? ' is-active' : ''}`}
              aria-selected={activeLens === 'tree'}
              aria-pressed={activeLens === 'tree'}
              onClick={() => onChangeLens('tree')}
            >
              继承与属性树
            </button>

            <button
              type="button"
              role="tab"
              data-testid="btn-atlas-mode-full"
              className={`atlas-lens-pill${activeLens === 'entity' ? ' is-active' : ''}`}
              aria-selected={activeLens === 'entity'}
              aria-pressed={activeLens === 'entity'}
              onClick={() => onChangeLens('entity')}
            >
              <span>实体类型</span>
              <span className="atlas-lens-count">{filteredEntitiesCount}</span>
            </button>
          </div>

          <div className="atlas-lens-header-right">
            <span className="atlas-schema-badge">Schema 类型层</span>
            {isFullscreen && fullscreenInspector && onToggleFullscreenInspector && (
              <ChromeIconButton
                size="sm"
                data-testid="atlas-btn-fullscreen-inspector-toggle"
                active={fullscreenInspectorOpen}
                accentActive={fullscreenInspectorOpen}
                aria-pressed={fullscreenInspectorOpen}
                label={fullscreenInspectorOpen ? '收起词项详情' : '展开词项详情'}
                title={
                  fullscreenInspectorOpen
                    ? '收起右侧词项详情面板'
                    : '展开右侧词项详情面板'
                }
                icon={<SidebarRightIcon open={fullscreenInspectorOpen} size={15} />}
                onClick={onToggleFullscreenInspector}
              />
            )}
            {activeLens === 'tree' && fullscreenToggleBtn}
          </div>
        </div>

      {activeLens === 'tree' && (
        <>
          <div className="atlas-lens-title-block" data-testid="atlas-graph-summary">
            <h3 className="atlas-serif-title">父类 · 子类 · 后代 · 属性</h3>
            <p className="atlas-lens-desc">
              以正交谱系卡片展示类的上下位继承链及本类/继承属性，彻底剥离跨树业务连线干扰。
            </p>
          </div>

          <AtlasOrthogonalTreeView
            index={yongxinIndex}
            activeEntityCode={activeTerm ? activeOwnerEntityCode : null}
            activeAttributeCode={
              activeTerm?.kind === 'attribute' || activeTerm?.kind === 'parameter'
                ? activeTerm.code
                : null
            }
            focusedTreeRootCode={focusedTreeRootCode}
            onFocusTreeRootChange={onFocusTreeRootChange}
            filteredEntityCodeSet={filteredEntityCodeSet}
            hasActiveFilter={hasActiveFilter}
            diffOpByCode={diffOpByCode}
            onSelectCode={onSelectCodeWithAutoUnfold}
            onClearSelection={onClearSelection}
            isFullscreen={isFullscreen}
          />
        </>
      )}

      {activeLens === 'entity' && (
        <>
          <div className="atlas-lens-title-block" data-testid="atlas-graph-summary">
            <h3 className="atlas-serif-title">实体关系图谱</h3>
            <p className="atlas-lens-desc">{g6Graph.summaryText}</p>
          </div>

          <div className="atlas-lens-subbar">
            <div className="atlas-depth-group" role="group" aria-label="层级收缩档位">
              <button
                type="button"
                data-testid="btn-depth-l1"
                className={`atlas-sub-btn${isAtL1 ? ' is-active' : ''}`}
                aria-pressed={isAtL1}
                onClick={() => onApplyPreset(1)}
              >
                L1
              </button>
              {hierarchyForest.maxLevel >= 2 && (
                <button
                  type="button"
                  data-testid="btn-depth-l2"
                  className={`atlas-sub-btn${isAtL2 ? ' is-active' : ''}`}
                  aria-pressed={isAtL2}
                  onClick={() => onApplyPreset(2)}
                >
                  L2
                </button>
              )}
              <button
                type="button"
                data-testid="btn-depth-all"
                className={`atlas-sub-btn${isAtFull ? ' is-active' : ''}`}
                aria-pressed={isAtFull}
                onClick={() => onApplyPreset(hierarchyForest.maxLevel)}
              >
                全量
              </button>
            </div>

            <label className="atlas-inline-check">
              <input
                type="checkbox"
                data-testid="toggle-overlay-relations"
                checked={overlayRelations}
                onChange={(e) => onOverlayRelationsChange(e.target.checked)}
              />
              <span>叠加跨树关系</span>
            </label>

            <label className="atlas-inline-check">
              <input
                type="checkbox"
                data-testid="toggle-expand-properties"
                checked={expandProperties}
                onChange={(e) => onExpandPropertiesChange(e.target.checked)}
              />
              <span>展开属性节点</span>
            </label>

            <label className="atlas-inline-check">
              <input
                type="checkbox"
                data-testid="toggle-show-all-labels"
                checked={showAllLabels}
                onChange={(e) => onShowAllLabelsChange(e.target.checked)}
              />
              <span>显示全部标签</span>
            </label>

            <div className="chrome-zoom-group" aria-label="图谱缩放与适配">
              {onZoomOut && (
                <ChromeIconButton
                  size="sm"
                  label="缩小图谱"
                  icon={<ZoomOutIcon size={14} />}
                  onClick={onZoomOut}
                />
              )}
              {onZoomIn && (
                <ChromeIconButton
                  size="sm"
                  label="放大图谱"
                  icon={<ZoomInIcon size={14} />}
                  onClick={onZoomIn}
                />
              )}
              {(onZoomOut || onZoomIn) && (
                <span className="chrome-toolbar-divider" aria-hidden="true" />
              )}
              <ChromeIconButton
                size="sm"
                data-testid="btn-atlas-fit-view"
                label="复位视图与布局"
                title="一键复位拖拽节点、分区聚焦与居中视野"
                icon={<FitCanvasIcon size={15} />}
                onClick={onFitView}
              />
              {fullscreenToggleBtn}
            </div>
          </div>
        </>
      )}

      {isG6Lens && (
        <>
          <div
            ref={chartHostRef}
            data-testid={canvasTestId}
            data-engine="antv-g6"
            data-mode={g6Graph.mode}
            data-node-count={String(g6Graph.data.nodes?.length ?? 0)}
            data-entity-count={String(g6Graph.entityNodeCount)}
            data-property-count={String(g6Graph.propertyNodeCount)}
            data-total-entities={String(g6Graph.totalEntityPoolCount)}
            data-edge-count={String(g6Graph.edgeCount)}
            className="atlas-canvas-container atlas-dot-paper-stage"
            aria-label="实体关系图谱画布"
          />

          <div className="atlas-stage-legend">
            <span>
              <i className="atlas-dot-entity" />
              客观域节点（单击主核聚焦 · 双击 (+N) 展开）
            </span>
            <span>
              <i className="atlas-dot-epistemic" />
              认知域节点
            </span>
            <span>
              <i className="atlas-dot-gold" />
              当前选中
            </span>
            {overlayRelations && (
              <span>
                <i className="atlas-line-copper" />
                跨树业务关系
              </span>
            )}
            {expandProperties && (
              <span>
                <i className="atlas-dot-attr" />
                数据属性节点
              </span>
            )}
          </div>
        </>
      )}
      </div>

      {isFullscreen && fullscreenInspectorOpen && fullscreenInspector && (
        <div
          className="atlas-fullscreen-inspector-slot"
          data-testid="atlas-fullscreen-inspector-slot"
        >
          <div className="atlas-fullscreen-inspector-bar">
            <span className="atlas-fullscreen-inspector-title">词项详情与文献依据</span>
            {onToggleFullscreenInspector && (
              <ChromeIconButton
                size="sm"
                data-testid="atlas-btn-close-fullscreen-inspector"
                label="收起词项详情"
                title="收起词项详情面板"
                icon={<CloseModalIcon size={15} />}
                onClick={onToggleFullscreenInspector}
              />
            )}
          </div>
          {fullscreenInspector}
        </div>
      )}
    </div>
  );
};
