import React from 'react';
import {
  ATLAS_V1_MODULES,
  ATLAS_V1_MODULE_MAP,
  type AgentScope,
  type AtlasModuleId,
  type DomainInfo,
  type PanoramaCoverageResponse,
} from '../../types/ontology';
import { isAtlasModuleId } from './qaScopeHelpers';

const ONTIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'ontic');
const EPISTEMIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'epistemic');

export interface QaScopeSelectorPanelProps {
  domains: DomainInfo[];
  selectedScopes: AgentScope[];
  selectedModuleId: AtlasModuleId | '';
  versionChoiceByDomain: Record<string, string>;
  panoramaCoverage: PanoramaCoverageResponse | null;
  isAllSelected: boolean;
  streaming: boolean;
  scopeSyncError: string | null;
  onToggleAllScopes: () => void;
  onToggleScopeDomain: (dom: DomainInfo) => void;
  onChangeScopeVersion: (dom: DomainInfo, nextVer: string) => void;
  onSelectModule: (moduleId: AtlasModuleId | '') => void;
}

export const QaScopeSelectorPanel: React.FC<QaScopeSelectorPanelProps> = ({
  domains,
  selectedScopes,
  selectedModuleId,
  versionChoiceByDomain,
  panoramaCoverage,
  isAllSelected,
  streaming,
  scopeSyncError,
  onToggleAllScopes,
  onToggleScopeDomain,
  onChangeScopeVersion,
  onSelectModule,
}) => {
  const singleDomainId =
    selectedScopes.length === 1 ? selectedScopes[0].domain_id : '';
  const selectedModuleMeta =
    selectedModuleId && isAtlasModuleId(selectedModuleId)
      ? ATLAS_V1_MODULE_MAP[selectedModuleId]
      : null;

  const getSingleDomainModCount = (modId: AtlasModuleId): number | null => {
    if (!panoramaCoverage || !singleDomainId) return null;
    const row = panoramaCoverage.mounted_matrix?.[singleDomainId];
    if (!row) return 0;
    return typeof row[modId] === 'number' ? row[modId] : 0;
  };

  const renderModulePill = (m: (typeof ATLAS_V1_MODULES)[number]) => {
    const isSelected = selectedModuleId === m.id;
    const isEpistemic = m.domain === 'epistemic';
    const count = getSingleDomainModCount(m.id);
    return (
      <button
        key={m.id}
        type="button"
        data-testid={`qa-scope-module-${m.id}`}
        className={`atlas-mod-pill ${isEpistemic ? 'is-epistemic' : ''} ${
          isSelected ? 'is-selected' : ''
        }`}
        aria-pressed={isSelected}
        disabled={streaming}
        title={m.shortDesc}
        onClick={() => onSelectModule(m.id)}
      >
        <span className="atlas-mod-pill-id">{m.id}</span>
        <span>{m.name}</span>
        {count !== null && (
          <span
            className={`atlas-mod-pill-count ${
              count > 0 ? 'is-mounted' : 'is-unbuilt'
            }`}
          >
            {count > 0 ? count : '未建'}
          </span>
        )}
      </button>
    );
  };

  return (
    <div
      className="subtle-region qa-scope-selector"
      data-testid="qa-scope-selector"
      role="region"
      aria-label="领域知识库范围选择器"
    >
      <div className="qa-scope-header">
        <div className="stack-sm qa-scope-heading">
          <strong>选择领域知识库范围</strong>
          <span className="meta-text">
            发送首问后锁定领域范围与模块边界，回答附馆藏文献或联网检索出处
          </span>
        </div>
        <button
          type="button"
          data-testid="qa-scope-select-all"
          className={isAllSelected ? 'is-selected' : ''}
          aria-pressed={isAllSelected}
          disabled={streaming || domains.length === 0}
          onClick={onToggleAllScopes}
        >
          全部领域知识库
        </button>
      </div>

      <div className="qa-scope-options">
        {domains.map((dom) => {
          const activeSc = selectedScopes.find((s) => s.domain_id === dom.id);
          const checked = Boolean(activeSc);
          const versions =
            dom.release_versions.length > 0
              ? dom.release_versions
              : [dom.head_version];
          const chosenVersion =
            activeSc?.version ||
            versionChoiceByDomain[dom.id] ||
            dom.head_version;
          return (
            <div
              key={dom.id}
              className={`qa-scope-option-row ${checked ? 'is-selected' : ''}`}
            >
              <button
                type="button"
                className={`qa-scope-pill ${checked ? 'is-selected' : ''}`}
                data-testid={`qa-scope-option-${dom.id}`}
                aria-pressed={checked}
                disabled={streaming}
                onClick={() => onToggleScopeDomain(dom)}
              >
                <span className="qa-scope-check" aria-hidden="true">
                  {checked ? '✓' : ''}
                </span>
                <span className="wrap-anywhere">{dom.display_name}</span>
              </button>
              <select
                className="qa-scope-version-select"
                data-testid={`qa-scope-version-${dom.id}`}
                aria-label={`${dom.display_name} 版本`}
                value={chosenVersion}
                disabled={streaming}
                onChange={(e) => onChangeScopeVersion(dom, e.target.value)}
              >
                {versions.map((ver) => (
                  <option key={ver} value={ver}>
                    {ver}
                  </option>
                ))}
              </select>
            </div>
          );
        })}
      </div>

      <div className="qa-scope-module-section" aria-label="全景模块范围选择">
        <div className="qa-scope-module-header">
          <span className="field-label">
            全景模块范围（单选限定 M1–M8，或保持整域兼容）
          </span>
          <button
            type="button"
            data-testid="qa-scope-module-all"
            className={`atlas-mod-pill ${selectedModuleId === '' ? 'is-selected' : ''}`}
            aria-pressed={selectedModuleId === ''}
            disabled={streaming}
            onClick={() => onSelectModule('')}
          >
            全部 / 兼容整域
          </button>
        </div>

        <div className="atlas-mod-picker-rows">
          <div className="atlas-mod-row">
            <span className="atlas-mod-row-label">
              客观本体域 OnticDomain (C-PSPP) · M1–M5
            </span>
            <div className="atlas-mod-pills">{ONTIC_MODULES.map(renderModulePill)}</div>
          </div>
          <div className="atlas-mod-row">
            <span className="atlas-mod-row-label is-epistemic">
              认知观测域 EpistemicDomain · M6–M8
            </span>
            <div className="atlas-mod-pills">{EPISTEMIC_MODULES.map(renderModulePill)}</div>
          </div>
        </div>

        {selectedModuleMeta && (
          <div
            className={`atlas-mod-boundary-box ${
              selectedModuleMeta.domain === 'epistemic' ? 'is-epistemic' : ''
            }`}
            data-testid="qa-scope-module-boundary"
          >
            <div className="atlas-mod-boundary-title">
              <span>
                已限定：{selectedModuleMeta.id} {selectedModuleMeta.name}
              </span>
              {singleDomainId && panoramaCoverage ? (
                <span className="meta-text">
                  {(getSingleDomainModCount(selectedModuleMeta.id) ?? 0) > 0
                    ? `已挂载 ${getSingleDomainModCount(selectedModuleMeta.id)} 个术语`
                    : '该材料尚缺此模块图谱'}
                </span>
              ) : null}
            </div>
            <span>{selectedModuleMeta.boundarySummary}</span>
            <span className="atlas-mod-boundary-neg">
              跨模块拦截：{selectedModuleMeta.negativeBoundary}（提问越界时将弹出分流卡片，不代答）
            </span>
          </div>
        )}
      </div>

      {selectedScopes.length === 0 && (
        <p
          className="qa-scope-empty-hint"
          data-testid="qa-scope-empty-hint"
          role="status"
        >
          请至少选择一个领域知识库
        </p>
      )}

      {scopeSyncError && (
        <p className="meta-text" role="alert">
          {scopeSyncError}
        </p>
      )}
    </div>
  );
};
