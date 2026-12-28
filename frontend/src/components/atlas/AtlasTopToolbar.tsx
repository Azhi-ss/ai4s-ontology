import React from 'react';
import { getExportHtmlUrl } from '../../api/client';
import {
  ATLAS_V1_MODULES,
  type AtlasModuleFilterId,
  type AtlasModuleId,
  type ModuleMaturityItem,
  type PatchEntry,
} from '../../types/ontology';
import {
  ChromeIconButton,
  DownloadExportIcon,
  SidebarLeftIcon,
  SidebarRightIcon,
} from '../common/ChromeIconButtons';
import { AtlasSelect } from '../common/AtlasSelect';
import { ATLAS_MODULE_FILTER_LABELS, stripModulePrefix } from '../termHelpers';

interface AtlasTopToolbarProps {
  domainId: string;
  selectedVersion: string;
  searchQuery: string;
  onSearchQueryChange: (q: string) => void;
  atlasModuleFilter: AtlasModuleFilterId;
  onAtlasModuleFilterChange: (mod: AtlasModuleFilterId) => void;
  allTermsCount: number;
  atlasModuleCounts: Record<string, number>;
  moduleMaturity?: ModuleMaturityItem[];
  crossModuleEdgeCount?: number;
  onExpandModuleInBuilder?: (mod: AtlasModuleId) => void;
  modules: string[];
  moduleFilter: string;
  onModuleFilterChange: (mod: string) => void;
  showDeprecated: boolean;
  onShowDeprecatedChange: (checked: boolean) => void;
  deprecatedCount: number;
  gapCount: number;
  showTreeCol?: boolean;
  showInspectorCol?: boolean;
  onToggleTreeCol?: () => void;
  onToggleInspectorCol?: () => void;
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
  moduleMaturity,
  crossModuleEdgeCount,
  onExpandModuleInBuilder,
  modules,
  moduleFilter,
  onModuleFilterChange,
  showDeprecated,
  onShowDeprecatedChange,
  deprecatedCount,
  gapCount,
  showTreeCol = true,
  showInspectorCol = true,
  onToggleTreeCol,
  onToggleInspectorCol,
  onOpenGapDrawer,
  onOpenDomainRules,
  diffEntries,
  diffTitle,
  onClearDiffPreview,
}) => {
  const maturityByMod = new Map<string, ModuleMaturityItem>();
  for (const m of moduleMaturity ?? []) {
    maturityByMod.set(m.module_id, m);
  }
  const builtPartitions = ATLAS_V1_MODULES.filter(
    (m) => (atlasModuleCounts[m.id] ?? 0) > 0,
  ).length;
  const activePartitionMaturity =
    atlasModuleFilter !== 'all' ? maturityByMod.get(atlasModuleFilter) : undefined;
  const isUnbuiltActivePartition =
    atlasModuleFilter !== 'all' && (atlasModuleCounts[atlasModuleFilter] ?? 0) === 0;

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

      <div className="atlas-toolbar atlas-toolbar-stacked">
        <div className="atlas-toolbar-top-row">
          <div className="atlas-toolbar-search-group">
            {onToggleTreeCol && (
              <ChromeIconButton
                data-testid="btn-atlas-toggle-tree"
                active={showTreeCol}
                aria-expanded={showTreeCol}
                label={showTreeCol ? '收起左侧概念目录' : '展开左侧概念目录'}
                icon={<SidebarLeftIcon open={showTreeCol} />}
                onClick={onToggleTreeCol}
              />
            )}
            <input
              type="search"
              className="atlas-search-input"
              data-testid="atlas-search-input"
              placeholder="搜索编码、名称、定义或引句…"
              value={searchQuery}
              onChange={(e) => onSearchQueryChange(e.target.value)}
              aria-label="检索本体条目"
            />
          </div>

          <div className="atlas-toolbar-right">
            <button
              type="button"
              className="chrome-ghost-action"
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
              className="chrome-ghost-action"
              data-testid="btn-domain-rules"
              onClick={onOpenDomainRules}
            >
              抽取规则
            </button>

            {domainId && selectedVersion && (
              <a
                className="chrome-ghost-action"
                data-testid="btn-export-offline-html"
                href={getExportHtmlUrl(domainId, selectedVersion)}
                download={`${domainId}-${selectedVersion}-atlas.html`}
                title="导出单文件离线交互图谱 HTML"
              >
                <DownloadExportIcon size={14} />
                <span>导出离线图谱</span>
              </a>
            )}

            {onToggleInspectorCol && (
              <>
                <span className="chrome-toolbar-divider" aria-hidden="true" />
                <ChromeIconButton
                  data-testid="btn-atlas-toggle-inspector"
                  active={showInspectorCol}
                  aria-expanded={showInspectorCol}
                  label={showInspectorCol ? '收起右侧术语详情' : '展开右侧术语详情'}
                  icon={<SidebarRightIcon open={showInspectorCol} />}
                  onClick={onToggleInspectorCol}
                />
              </>
            )}
          </div>
        </div>

        <div className="atlas-toolbar-filter-row">
          <div
            className="atlas-m-filter-group"
            role="group"
            aria-label="顶层全景模块筛选"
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
                  const mat = opt.id !== 'all' ? maturityByMod.get(opt.id) : undefined;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      data-testid={`atlas-m-filter-${opt.id}`}
                      className={`atlas-m-filter-pill${opt.isOntic ? ' is-ontic' : ''}${
                        isActive ? ' is-selected' : ''
                      }`}
                      aria-pressed={isActive}
                      title={
                        mat
                          ? `${mat.module_name} · ${mat.maturity_label}（${mat.term_count} 项，跨分区关联 ${mat.cross_module_edge_count} 条）`
                          : undefined
                      }
                      onClick={() => onAtlasModuleFilterChange(opt.id)}
                    >
                      <span>{ATLAS_MODULE_FILTER_LABELS[opt.id]}</span>
                      <span className="atlas-m-filter-count">
                        {opt.id !== 'all' && count === 0 ? '未建' : count}
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
          </div>

          {modules.length > 0 && (
            <AtlasSelect
              size="sm"
              ariaLabel="原图谱内模块筛选"
              testId="atlas-module-select"
              value={moduleFilter}
              options={[
                { value: 'all', label: `全部子模块 (${modules.length})` },
                ...modules.map((m) => ({ value: m, label: stripModulePrefix(m) || m })),
              ]}
              onChange={onModuleFilterChange}
            />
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

        <div className="atlas-wm-summary-strip" data-testid="atlas-world-model-bar">
          <span>
            {atlasModuleFilter === 'all' ? (
              <>
                <strong>材料统一融合大图</strong> · 已建{' '}
                <strong>{builtPartitions}/8</strong> 分区 · 共{' '}
                <strong>{allTermsCount}</strong> 项术语
                {typeof crossModuleEdgeCount === 'number' && (
                  <>
                    {' '}
                    · 跨分区语义连线 <strong>{crossModuleEdgeCount}</strong> 条
                  </>
                )}
              </>
            ) : (
              <>
                当前分区：
                <strong>{ATLAS_MODULE_FILTER_LABELS[atlasModuleFilter]}</strong> ·{' '}
                {activePartitionMaturity
                  ? `${activePartitionMaturity.maturity_label}（${activePartitionMaturity.term_count} 项，跨分区连线 ${activePartitionMaturity.cross_module_edge_count} 条）`
                  : `${atlasModuleCounts[atlasModuleFilter] ?? 0} 项术语`}
              </>
            )}
          </span>
          {isUnbuiltActivePartition && onExpandModuleInBuilder && (
            <button
              type="button"
              className="builder-preset-chip is-active"
              data-testid={`atlas-expand-module-${atlasModuleFilter}`}
              onClick={() => onExpandModuleInBuilder(atlasModuleFilter)}
            >
              + 在原图上增量扩充「{ATLAS_MODULE_FILTER_LABELS[atlasModuleFilter]}」
            </button>
          )}
        </div>
      </div>
    </>
  );
};
