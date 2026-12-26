import React, { useMemo, useState } from 'react';
import type { OntologyBundle, PatchEntry } from '../../types/ontology';
import { ChromeIconButton, FitCanvasIcon } from '../common/ChromeIconButtons';
import {
  filterBundleAndPatchByExcludedCodes,
  useAtlasStageModel,
} from './useAtlasStageModel';

interface AtlasCompactGraphStageProps {
  mergedBundle: OntologyBundle;
  patchEntries: PatchEntry[];
  excludedCodes?: ReadonlySet<string>;
  testId?: string;
  height?: number;
  selectedCode?: string | null;
  onSelectNode?: (code: string) => void;
  headerRightSlot?: React.ReactNode;
}

export const AtlasCompactGraphStage: React.FC<AtlasCompactGraphStageProps> = ({
  mergedBundle,
  patchEntries,
  excludedCodes,
  testId = 'atlas-compact-canvas',
  height = 320,
  selectedCode: controlledSelectedCode,
  onSelectNode,
  headerRightSlot,
}) => {
  const [internalSelectedCode, setInternalSelectedCode] = useState<string | null>(null);
  const selectedCode =
    controlledSelectedCode !== undefined ? controlledSelectedCode : internalSelectedCode;

  const { bundle: filteredBundle, patchEntries: filteredPatch } = useMemo(
    () => filterBundleAndPatchByExcludedCodes(mergedBundle, patchEntries, excludedCodes),
    [excludedCodes, mergedBundle, patchEntries],
  );

  const stage = useAtlasStageModel({
    bundle: filteredBundle,
    domainId: filteredBundle.domain_id || 'draft_preview',
    selectedVersion: filteredBundle.version || 'draft',
    selectedCode,
    onSelectCode: (code) => {
      if (onSelectNode) {
        onSelectNode(code);
      } else {
        setInternalSelectedCode(code);
      }
    },
    diffEntries: filteredPatch,
    initialLens: 'entity',
  });

  if (filteredBundle.entity_types.length === 0 && filteredPatch.length === 0) {
    return (
      <div
        className="atlas-scholarly-surface atlas-compact-empty"
        data-testid={testId}
      >
        <p className="meta-text">当前无可渲染的实体节点（可能已被全部取消勾选）。</p>
      </div>
    );
  }

  return (
    <div className="atlas-scholarly-surface atlas-compact-stage">
      <div className="atlas-compact-toolbar" data-testid={`${testId}-toolbar`}>
        <div className="atlas-depth-group" role="group" aria-label="层级收缩档位">
          <button
            type="button"
            data-testid="btn-compact-depth-l1"
            className={`atlas-sub-btn${stage.isAtL1 ? ' is-active' : ''}`}
            aria-pressed={stage.isAtL1}
            onClick={() => stage.applyForestPreset(1)}
          >
            L1
          </button>
          {stage.hierarchyForest.maxLevel >= 2 && (
            <button
              type="button"
              data-testid="btn-compact-depth-l2"
              className={`atlas-sub-btn${stage.isAtL2 ? ' is-active' : ''}`}
              aria-pressed={stage.isAtL2}
              onClick={() => stage.applyForestPreset(2)}
            >
              L2
            </button>
          )}
          <button
            type="button"
            data-testid="btn-compact-depth-all"
            className={`atlas-sub-btn${stage.isAtFull ? ' is-active' : ''}`}
            aria-pressed={stage.isAtFull}
            onClick={() => stage.applyForestPreset(stage.hierarchyForest.maxLevel)}
          >
            全量
          </button>
        </div>

        <div className="atlas-compact-actions">
          <ChromeIconButton
            size="sm"
            data-testid="btn-compact-fit-view"
            label="适应画布"
            title="将当前可见图谱适配至画布中心"
            icon={<FitCanvasIcon size={15} />}
            onClick={stage.handleFitView}
          />
          {headerRightSlot}
        </div>
      </div>

      <div
        ref={stage.chartHostRef}
        data-testid={testId}
        data-engine="antv-g6"
        data-mode={stage.g6Graph.mode}
        data-node-count={String(stage.g6Graph.data.nodes?.length ?? 0)}
        data-entity-count={String(stage.g6Graph.entityNodeCount)}
        data-total-entities={String(stage.g6Graph.totalEntityPoolCount)}
        data-edge-count={String(stage.g6Graph.edgeCount)}
        className="atlas-canvas-container atlas-dot-paper-stage atlas-compact-canvas"
        style={{ height: `${height}px` }}
        aria-label="本体图谱预览画布"
      />

      <div className="atlas-stage-legend atlas-compact-legend">
        <span>
          <i className="atlas-dot-entity" />
          青瓷实体（双击 (+N) 展开）
        </span>
        <span>
          <i className="atlas-dot-gold" />
          选中
        </span>
        {filteredPatch.length > 0 && (
          <span className="meta-text">
            差异高亮：+新增 / ~修改 / -废弃（共 {filteredPatch.length} 项）
          </span>
        )}
      </div>
    </div>
  );
};
