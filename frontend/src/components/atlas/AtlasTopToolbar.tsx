import React from 'react';
import { getExportHtmlUrl } from '../../api/client';
import {
  ATLAS_V1_MODULES,
  type AtlasModuleFilterId,
  type PatchEntry,
} from '../../types/ontology';
import { ATLAS_MODULE_FILTER_LABELS } from '../termHelpers';

interface AtlasTopToolbarProps {
  domainId: string;
  selectedVersion: string;
  searchQuery: string;
  onSearchQueryChange: (q: string) => void;
  atlasModuleFilter: AtlasModuleFilterId;
  onAtlasModuleFilterChange: (mod: AtlasModuleFilterId) => void;
  allTermsCount: number;
  atlasModuleCounts: Record<string, number>;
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

const ONTIC_FILTER_OPTIONS: ReadonlyArray<{ id: AtlasModuleFilterId; isOntic?: boolean }> = [
  { id: 'all' },
  ...ATLAS_V1_MODULES.filter((m) => m.domain === 'ontic').map((m) => ({
    id: m.id,
    isOntic: true,
  })),
];

const EPISTEMIC_FILTER_OPTIONS: ReadonlyArray<{ id: AtlasModuleFilterId; isOntic?: boolean }> =
  ATLAS_V1_MODULES.filter((m) => m.domain === 'epistemic').map((m) => ({
    id: m.id,
    isOntic: false,
  }));

export const AtlasTopToolbar: React.FC<AtlasTopToolbarProps> = ({
  domainId,
  selectedVersion,
  searchQuery,
  onSearchQueryChange,
  atlasModuleFilter,
  onAtlasModuleFilterChange,
  allTermsCount,
  atlasModuleCounts,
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

          <div
            className="atlas-m-filter-group"
            role="group"
            aria-label="顶层全景模块筛选 (M1–M8)"
          >
            {[ONTIC_FILTER_OPTIONS, EPISTEMIC_FILTER_OPTIONS].map((group, gIdx) => (
              <div
                key={gIdx === 0 ? 'ontic' : 'epistemic'}
                className="atlas-m-subgroup"
                data-module-group={gIdx === 0 ? 'ontic' : 'epistemic'}
              >
                {group.map((opt) => {
                  const isActive = atlasModuleFilter === opt.id;
                  const count =
                    opt.id === 'all' ? allTermsCount : atlasModuleCounts[opt.id] ?? 0;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      data-testid={`atlas-m-filter-${opt.id}`}
                      className={`atlas-m-filter-pill${opt.isOntic ? ' is-ontic' : ''}${
                        isActive ? ' is-selected' : ''
                      }`}
                      aria-pressed={isActive}
                      onClick={() => onAtlasModuleFilterChange(opt.id)}
                    >
                      <span>{ATLAS_MODULE_FILTER_LABELS[opt.id]}</span>
                      <span className="atlas-m-filter-count">{count}</span>
                    </button>
                  );
                })}
              </div>
            ))}
          </div>

          {modules.length > 0 && (
            <select
              aria-label="原图谱内模块筛选"
              data-testid="atlas-module-select"
              value={moduleFilter}
              onChange={(e) => onModuleFilterChange(e.target.value)}
              style={{ width: 'auto', minWidth: '130px' }}
            >
              <option value="all">全部子模块 ({modules.length})</option>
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
