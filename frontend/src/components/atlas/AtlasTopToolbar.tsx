import React from 'react';
import { getExportHtmlUrl } from '../../api/client';
import type { PatchEntry, StageFilterId } from '../../types/ontology';
import { STAGE_LABELS } from '../termHelpers';

interface AtlasTopToolbarProps {
  domainId: string;
  selectedVersion: string;
  searchQuery: string;
  onSearchQueryChange: (q: string) => void;
  stageFilter: StageFilterId;
  onStageFilterChange: (stage: StageFilterId) => void;
  allTermsCount: number;
  stageCounts: Record<string, number>;
  modules: string[];
  moduleFilter: string;
  onModuleFilterChange: (mod: string) => void;
  showDeprecated: boolean;
  onShowDeprecatedChange: (checked: boolean) => void;
  deprecatedCount: number;
  gapCount: number;
  onOpenGapDrawer: () => void;
  onOpenDomainRules: () => void;
  diffEntries: PatchEntry[];
  diffTitle: string | null;
  onClearDiffPreview?: () => void;
}

export const AtlasTopToolbar: React.FC<AtlasTopToolbarProps> = ({
  domainId,
  selectedVersion,
  searchQuery,
  onSearchQueryChange,
  stageFilter,
  onStageFilterChange,
  allTermsCount,
  stageCounts,
  modules,
  moduleFilter,
  onModuleFilterChange,
  showDeprecated,
  onShowDeprecatedChange,
  deprecatedCount,
  gapCount,
  onOpenGapDrawer,
  onOpenDomainRules,
  diffEntries,
  diffTitle,
  onClearDiffPreview,
}) => {
  return (
    <>
      {diffEntries.length > 0 && (
        <div
          data-testid="atlas-diff-banner"
          className="row-wrap atlas-diff-banner"
        >
          <div className="row-wrap" style={{ gap: 10 }}>
            <span className="tag atlas-diff-tag">红绿 Diff 预览</span>
            <strong style={{ fontSize: 13 }}>{diffTitle || '拟变更影响预览'}</strong>
            <span className="meta-text">
              绿 [+新] {diffEntries.filter((e) => e.op === 'add').length} · 琥珀 [~改]{' '}
              {diffEntries.filter((e) => e.op === 'modify').length} · 红 [-废]{' '}
              {
                diffEntries.filter(
                  (e) => e.op === 'deprecate' || e.op === 'delete',
                ).length
              }
            </span>
          </div>
          {onClearDiffPreview && (
            <button type="button" onClick={onClearDiffPreview}>
              退出红绿 Diff 预览
            </button>
          )}
        </div>
      )}

      <div className="atlas-toolbar">
        <div className="atlas-toolbar-left">
          <input
            type="search"
            className="atlas-search-input"
            data-testid="atlas-search-input"
            placeholder="搜索编码、名称、定义或引句…"
            value={searchQuery}
            onChange={(e) => onSearchQueryChange(e.target.value)}
            aria-label="检索本体条目"
          />

          <div className="row-wrap" role="group" aria-label="工艺环节筛选">
            {(['all', 'recipe', 'process', 'characterize', 'quality'] as StageFilterId[]).map(
              (stageId) => {
                const isActive = stageFilter === stageId;
                const count =
                  stageId === 'all' ? allTermsCount : stageCounts[stageId] ?? 0;
                return (
                  <button
                    key={stageId}
                    type="button"
                    data-testid={`stage-filter-${stageId}`}
                    className={isActive ? 'is-selected' : ''}
                    aria-pressed={isActive}
                    onClick={() => onStageFilterChange(stageId)}
                  >
                    <span>{STAGE_LABELS[stageId]}</span>
                    <span className="meta-text">{count}</span>
                  </button>
                );
              },
            )}
          </div>

          {modules.length > 0 && (
            <select
              aria-label="按域内模块筛选"
              data-testid="atlas-module-select"
              value={moduleFilter}
              onChange={(e) => onModuleFilterChange(e.target.value)}
              style={{ width: 'auto', minWidth: '130px' }}
            >
              <option value="all">全部模块 ({modules.length})</option>
              {modules.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          )}

          <label className="switch-label">
            <input
              type="checkbox"
              data-testid="toggle-show-deprecated"
              checked={showDeprecated}
              onChange={(e) => onShowDeprecatedChange(e.target.checked)}
            />
            <span>显示已废弃 ({deprecatedCount})</span>
          </label>
        </div>

        <div className="atlas-toolbar-right">
          <button
            type="button"
            data-testid="btn-gap-drawer"
            onClick={onOpenGapDrawer}
          >
            <span>缺口候选</span>
            {gapCount > 0 && (
              <span className="tag" data-testid="gap-actionable-badge">
                {gapCount}
              </span>
            )}
          </button>

          <button
            type="button"
            data-testid="btn-domain-rules"
            onClick={onOpenDomainRules}
          >
            抽取规则
          </button>

          {domainId && selectedVersion && (
            <a
              className="btn-link"
              data-testid="btn-export-offline-html"
              href={getExportHtmlUrl(domainId, selectedVersion)}
              download={`${domainId}-${selectedVersion}-atlas.html`}
            >
              导出离线图谱
            </a>
          )}
        </div>
      </div>
    </>
  );
};
