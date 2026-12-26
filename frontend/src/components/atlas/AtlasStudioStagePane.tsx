import React from 'react';
import type { PatchEntry, UnifiedTermItem } from '../../types/ontology';
import {
  ChromeIconButton,
  FitCanvasIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from '../common/ChromeIconButtons';
import { AtlasSelect } from '../common/AtlasSelect';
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
  filteredEntityCodeSet: ReadonlySet<string> | null;
  hasActiveFilter: boolean;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
  effectiveRelFilter: string;
  onRelFilterChange: (nextRel: string) => void;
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
  g6Graph: AtlasG6GraphResult;
  chartHostRef: React.RefObject<HTMLDivElement>;
  canvasTestId?: string;
}

export const AtlasStudioStagePane: React.FC<AtlasStudioStagePaneProps> = ({
  activeLens,
  onChangeLens,
  filteredEntitiesCount,
  yongxinIndex,
  activeTerm,
  activeOwnerEntityCode,
  filteredEntityCodeSet,
  hasActiveFilter,
  diffOpByCode,
  effectiveRelFilter,
  onRelFilterChange,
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
  g6Graph,
  chartHostRef,
  canvasTestId = 'atlas-echarts-canvas',
}) => {
  const isG6Lens = activeLens === 'connections' || activeLens === 'entity';

  return (
    <div className="atlas-graph-panel">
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
            data-testid="btn-atlas-focus-selected"
            className={`atlas-lens-pill${activeLens === 'connections' ? ' is-active' : ''}`}
            aria-selected={activeLens === 'connections'}
            aria-pressed={activeLens === 'connections'}
            onClick={() => onChangeLens('connections')}
          >
            实体关系图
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

        <span className="atlas-schema-badge">Schema 类型层</span>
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
            activeEntityCode={activeOwnerEntityCode}
            activeAttributeCode={
              activeTerm?.kind === 'attribute' || activeTerm?.kind === 'parameter'
                ? activeTerm.code
                : null
            }
            filteredEntityCodeSet={filteredEntityCodeSet}
            hasActiveFilter={hasActiveFilter}
            diffOpByCode={diffOpByCode}
            onSelectCode={onSelectCodeWithAutoUnfold}
          />
        </>
      )}

      {activeLens === 'connections' && (
        <>
          <div className="atlas-lens-title-block" data-testid="atlas-graph-summary">
            <h3 className="atlas-serif-title">实体类型之间，直接用关系名称连接</h3>
            <p className="atlas-lens-desc">{g6Graph.summaryText}</p>
          </div>

          <div className="atlas-lens-subbar">
            <AtlasSelect
              size="sm"
              ariaLabel="按业务关系筛选胶囊连线"
              testId="atlas-rel-filter-select"
              className="atlas-rel-select"
              value={effectiveRelFilter}
              options={[
                { value: 'all', label: '当前实体的全部允许关系' },
                ...yongxinIndex.relations.map((r) => ({
                  value: r.code,
                  label: `按关系查看：${r.name} (${r.code})`,
                })),
              ]}
              onChange={onRelFilterChange}
            />

            <span className="atlas-sub-hint">
              点击任意周边青瓷胶囊，即可切换以该实体为中心继续巡航
            </span>

            <div className="chrome-zoom-group" aria-label="关系图缩放与适配">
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
                label="适配画布"
                title="将当前图谱居中适配至画布"
                icon={<FitCanvasIcon size={15} />}
                onClick={onFitView}
              />
            </div>
          </div>
        </>
      )}

      {activeLens === 'entity' && (
        <>
          <div className="atlas-lens-title-block" data-testid="atlas-graph-summary">
            <h3 className="atlas-serif-title">实体的纯净继承层级（L1 / L2 / 全量）</h3>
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
                label="适配画布"
                title="将当前可见图谱适配至画布中心"
                icon={<FitCanvasIcon size={15} />}
                onClick={onFitView}
              />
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
            aria-label={
              activeLens === 'connections'
                ? '本体实体业务关系胶囊图'
                : '本体实体纯净继承簇图'
            }
          />

          <div className="atlas-stage-legend">
            {activeLens === 'connections' ? (
              <>
                <span>
                  <i className="atlas-pill-center-swatch" />
                  当前中心实体
                </span>
                <span>
                  <i className="atlas-pill-neighbor-swatch" />
                  关联实体胶囊
                </span>
                <span>
                  <i className="atlas-line-copper" />
                  本类直接关系
                </span>
                <span>
                  <i className="atlas-line-dashed" />
                  继承上位类关系
                </span>
              </>
            ) : (
              <>
                <span>
                  <i className="atlas-dot-entity" />
                  青瓷实体圆点（双击 (+N) 0px 跳动展开下一层）
                </span>
                <span>
                  <i className="atlas-dot-gold" />
                  当前鎏金选中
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
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
};
