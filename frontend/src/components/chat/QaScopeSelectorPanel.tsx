import React from 'react';
import {
  ATLAS_V1_MODULES,
  type AgentScope,
  type AtlasModuleId,
  type DomainInfo,
  type PanoramaCoverageResponse,
} from '../../types/ontology';
import { AtlasSelect } from '../common/AtlasSelect';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';

const ONTIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'ontic');
const EPISTEMIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'epistemic');

export interface QaScopeSelectorPanelProps {
  domains: DomainInfo[];
  selectedScopes: AgentScope[];
  selectedModuleId?: AtlasModuleId | '';
  versionChoiceByDomain: Record<string, string>;
  panoramaCoverage: PanoramaCoverageResponse | null;
  streaming: boolean;
  scopeSyncError: string | null;
  onToggleScopeDomain: (dom: DomainInfo) => void;
  onChangeScopeVersion: (dom: DomainInfo, nextVer: string) => void;
  onSelectModule?: (moduleId: AtlasModuleId | '') => void;
}

export const QaScopeSelectorPanel: React.FC<QaScopeSelectorPanelProps> = ({
  domains,
  selectedScopes,
  versionChoiceByDomain,
  panoramaCoverage,
  streaming,
  scopeSyncError,
  onToggleScopeDomain,
  onChangeScopeVersion,
}) => {
  const singleDomainId =
    selectedScopes.length === 1 ? selectedScopes[0].domain_id : '';
  const selectedDomainInfo =
    domains.find((d) => d.id === singleDomainId) ?? null;

  const getSingleDomainModCount = (modId: AtlasModuleId): number | null => {
    if (!panoramaCoverage || !singleDomainId) return null;
    const row = panoramaCoverage.mounted_matrix?.[singleDomainId];
    if (!row) return 0;
    return typeof row[modId] === 'number' ? row[modId] : 0;
  };

  const mountedCount = singleDomainId && panoramaCoverage
    ? ATLAS_V1_MODULES.filter((m) => (getSingleDomainModCount(m.id) ?? 0) > 0).length
    : null;

  const renderCoverageBadge = (m: (typeof ATLAS_V1_MODULES)[number]) => {
    const isEpistemic = m.domain === 'epistemic';
    const count = getSingleDomainModCount(m.id);
    const isMounted = typeof count === 'number' && count > 0;
    return (
      <span
        key={m.id}
        data-testid={`qa-scope-coverage-${m.id}`}
        className={`qa-coverage-chip ${isEpistemic ? 'is-epistemic' : ''} ${
          isMounted ? 'is-mounted' : 'is-unbuilt'
        }`}
        title={`${m.name}：${m.shortDesc}`}
      >
        <span>{m.name}</span>
        {count !== null && (
          <span className="qa-coverage-chip-count">
            {isMounted ? count : '待扩充'}
          </span>
        )}
      </span>
    );
  };

  return (
    <div
      className="subtle-region qa-scope-selector"
      data-testid="qa-scope-selector"
      role="region"
      aria-label="材料知识库范围选择器"
    >
      <div className="qa-scope-header">
        <div className="stack-sm qa-scope-heading">
          <strong>选择材料/领域知识库（全域打通）</strong>
          <span className="meta-text">
            同一材料下 C-PSPP 与认知观测域已全域打通，直接提问即可跨分区检索全部馆藏文献，无需猜模块
          </span>
        </div>
      </div>

      <div className="qa-scope-options" role="radiogroup" aria-label="材料领域单选">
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
                  {checked ? '●' : '○'}
                </span>
                <span className="wrap-anywhere">{dom.display_name}</span>
              </button>
              <AtlasSelect
                size="sm"
                className="qa-scope-version-select"
                testId={`qa-scope-version-${dom.id}`}
                ariaLabel={`${dom.display_name} 版本`}
                value={chosenVersion}
                disabled={streaming}
                options={versions.map((ver) => ({
                  value: ver,
                  label: formatDisplayVersion(ver),
                  title: formatVersionTitle(ver),
                }))}
                onChange={(nextVer) => onChangeScopeVersion(dom, nextVer)}
              />
            </div>
          );
        })}
      </div>

      {singleDomainId && (
        <div
          className="qa-scope-unified-overview"
          data-testid="qa-scope-unified-overview"
          aria-label="当前材料统一大图覆盖概览"
        >
          <div className="qa-scope-module-header">
            <span className="field-label">
              {selectedDomainInfo?.display_name || singleDomainId} · 统一大图已打通分区
              {mountedCount !== null ? `（已建 ${mountedCount}/8 分区）` : ''}
            </span>
            <span className="meta-text">只读覆盖概览 · 全域检索不拒答</span>
          </div>

          <div className="qa-coverage-rows">
            <div className="qa-coverage-row">
              <span className="qa-coverage-row-label">C-PSPP</span>
              <div className="qa-coverage-chips">
                {ONTIC_MODULES.map(renderCoverageBadge)}
              </div>
            </div>
            <div className="qa-coverage-row">
              <span className="qa-coverage-row-label is-epistemic">认知观测</span>
              <div className="qa-coverage-chips">
                {EPISTEMIC_MODULES.map(renderCoverageBadge)}
              </div>
            </div>
          </div>
        </div>
      )}

      {selectedScopes.length === 0 && (
        <p
          className="qa-scope-empty-hint"
          data-testid="qa-scope-empty-hint"
          role="status"
        >
          请先选择一个材料/领域知识库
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
