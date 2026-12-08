import React from 'react';
import type { ActorInfo, DomainInfo } from '../types/ontology';

export type NavTabId = 'atlas' | 'chat' | 'maturity' | 'releases';

interface DomainShellProps {
  actor: ActorInfo | string;
  dataDirName: string;
  domains: DomainInfo[];
  selectedDomainId: string;
  selectedVersion: string;
  activeNav: NavTabId;
  pendingReleaseCount: number;
  onSelectDomain: (domainId: string) => void;
  onSelectVersion: (version: string) => void;
  onChangeNav: (nav: NavTabId) => void;
}

export const DomainShell: React.FC<DomainShellProps> = ({
  actor,
  dataDirName,
  domains,
  selectedDomainId,
  selectedVersion,
  activeNav,
  pendingReleaseCount,
  onSelectDomain,
  onSelectVersion,
  onChangeNav,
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
      <div className="shell-left">
        <span className="brand-title">行业本体工作台</span>
        <div className="header-selects">
          <select
            aria-label="选择材料领域"
            data-testid="domain-selector"
            className="header-select"
            value={selectedDomainId}
            onChange={(e) => onSelectDomain(e.target.value)}
          >
            {domains.map((d) => (
              <option key={d.id} value={d.id}>
                {d.display_name} ({d.head_version})
              </option>
            ))}
          </select>

          <select
            id="version-selector"
            aria-label="选择发布版本"
            data-testid="version-selector"
            className="header-select"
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
      </div>

      <nav className="nav-tabs" aria-label="工作台视图">
        <button
          type="button"
          data-testid="nav-atlas"
          className={`nav-tab ${activeNav === 'atlas' ? 'is-active' : ''}`}
          aria-current={activeNav === 'atlas' ? 'page' : undefined}
          onClick={() => onChangeNav('atlas')}
        >
          本体图谱
        </button>
        <button
          type="button"
          data-testid="nav-chat"
          className={`nav-tab ${activeNav === 'chat' ? 'is-active' : ''}`}
          aria-current={activeNav === 'chat' ? 'page' : undefined}
          onClick={() => onChangeNav('chat')}
        >
          智能问答
        </button>
        <button
          type="button"
          data-testid="nav-maturity"
          className={`nav-tab ${activeNav === 'maturity' ? 'is-active' : ''}`}
          aria-current={activeNav === 'maturity' ? 'page' : undefined}
          onClick={() => onChangeNav('maturity')}
        >
          成熟度
        </button>
        <button
          type="button"
          data-testid="nav-releases"
          className={`nav-tab ${activeNav === 'releases' ? 'is-active' : ''}`}
          aria-current={activeNav === 'releases' ? 'page' : undefined}
          onClick={() => onChangeNav('releases')}
        >
          <span>变更与发版</span>
          {pendingReleaseCount > 0 && (
            <span className="tag" data-testid="nav-releases-badge">
              {pendingReleaseCount}
            </span>
          )}
        </button>
      </nav>

      <div className="shell-right" title={`数据仓：${dataDirName}`}>
        <span>负责人：{actorName}</span>
        <span>·</span>
        <span>{dataDirName}</span>
      </div>
    </header>
  );
};
