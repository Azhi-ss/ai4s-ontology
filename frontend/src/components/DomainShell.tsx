import React from 'react';
import { getExportHtmlUrl, getOriginalHtmlUrl } from '../api/client';
import type { ActorInfo, DomainInfo } from '../types/ontology';

export type NavTabId = 'atlas' | 'maturity' | 'topics' | 'releases';

interface DomainShellProps {
  actor: ActorInfo | string;
  dataDirName: string;
  domains: DomainInfo[];
  selectedDomainId: string;
  selectedVersion: string;
  activeNav: NavTabId;
  gapCount: number;
  pendingDraftCount: number;
  onSelectDomain: (domainId: string) => void;
  onSelectVersion: (version: string) => void;
  onChangeNav: (nav: NavTabId) => void;
  onOpenMaturityDrawer: () => void;
  onOpenGapDrawer: () => void;
  onOpenQaDrawer: () => void;
  onOpenDomainRules: () => void;
}

export const DomainShell: React.FC<DomainShellProps> = ({
  actor,
  dataDirName,
  domains,
  selectedDomainId,
  selectedVersion,
  activeNav,
  gapCount,
  pendingDraftCount,
  onSelectDomain,
  onSelectVersion,
  onChangeNav,
  onOpenMaturityDrawer,
  onOpenGapDrawer,
  onOpenQaDrawer,
  onOpenDomainRules,
}) => {
  const actorName = typeof actor === 'string' ? actor : actor?.name || '领域负责人';
  const currentDomain = domains.find((d) => d.id === selectedDomainId);
  const versions = currentDomain?.release_versions?.length
    ? currentDomain.release_versions
    : selectedVersion
      ? [selectedVersion]
      : [];

  return (
    <header className="shell-header">
      <div className="shell-top-row">
        <div className="brand-group">
          <h1 className="brand-title">行业本体工作台</h1>
          <span className="actor-chip" title={`数据仓：${dataDirName}`}>
            负责人：{actorName} · {dataDirName}
          </span>
        </div>

        <nav className="domain-tabs" aria-label="行业领域切换">
          {domains.map((d) => {
            const isActive = d.id === selectedDomainId;
            return (
              <button
                key={d.id}
                type="button"
                data-testid={`domain-tab-${d.id}`}
                className={`domain-tab ${isActive ? 'is-active' : ''}`}
                aria-pressed={isActive}
                onClick={() => onSelectDomain(d.id)}
              >
                <span>{d.display_name}</span>
                <span className="tag mono">{d.head_version}</span>
              </button>
            );
          })}
        </nav>
      </div>

      <div className="shell-controls-row">
        <nav className="nav-tabs" aria-label="工作台视图">
          <button
            type="button"
            data-testid="nav-atlas"
            className={activeNav === 'atlas' ? 'is-active' : ''}
            aria-current={activeNav === 'atlas' ? 'page' : undefined}
            onClick={() => onChangeNav('atlas')}
          >
            本体图谱
          </button>
          <button
            type="button"
            data-testid="nav-maturity"
            className={activeNav === 'maturity' ? 'is-active' : ''}
            aria-current={activeNav === 'maturity' ? 'page' : undefined}
            onClick={() => onChangeNav('maturity')}
          >
            成熟度矩阵
          </button>
          <button
            type="button"
            data-testid="nav-topics"
            className={activeNav === 'topics' ? 'is-active' : ''}
            aria-current={activeNav === 'topics' ? 'page' : undefined}
            onClick={() => onChangeNav('topics')}
          >
            议题与草稿导入
          </button>
          <button
            type="button"
            data-testid="nav-releases"
            className={activeNav === 'releases' ? 'is-active' : ''}
            aria-current={activeNav === 'releases' ? 'page' : undefined}
            onClick={() => onChangeNav('releases')}
          >
            <span>审阅与发版</span>
            {pendingDraftCount > 0 && (
              <span className="tag tag-warning">{pendingDraftCount}</span>
            )}
          </button>
        </nav>

        <div className="version-and-actions">
          <div className="version-select-wrap">
            <label htmlFor="version-selector">发布版</label>
            <select
              id="version-selector"
              data-testid="version-selector"
              value={selectedVersion}
              onChange={(e) => onSelectVersion(e.target.value)}
            >
              {versions.map((ver) => (
                <option key={ver} value={ver}>
                  {ver}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            data-testid="btn-domain-maturity-drawer"
            onClick={onOpenMaturityDrawer}
          >
            本域成熟度
          </button>

          <button
            type="button"
            data-testid="btn-gap-drawer"
            onClick={onOpenGapDrawer}
          >
            <span>缺口候选</span>
            {gapCount > 0 && <span className="tag">{gapCount}</span>}
          </button>

          <button
            type="button"
            data-testid="btn-qa-drawer"
            onClick={onOpenQaDrawer}
          >
            检索与问答
          </button>

          <button
            type="button"
            data-testid="btn-domain-rules"
            onClick={onOpenDomainRules}
          >
            抽取规则
          </button>

          {selectedDomainId && (
            <a
              className="btn-link"
              data-testid="link-original-html"
              href={getOriginalHtmlUrl(selectedDomainId)}
              target="_blank"
              rel="noopener noreferrer"
            >
              原件 HTML
            </a>
          )}

          {selectedDomainId && selectedVersion && (
            <a
              className="btn-link"
              data-testid="btn-export-offline-html"
              href={getExportHtmlUrl(selectedDomainId, selectedVersion)}
              download={`${selectedDomainId}-${selectedVersion}-atlas.html`}
            >
              导出离线图谱
            </a>
          )}
        </div>
      </div>
    </header>
  );
};
