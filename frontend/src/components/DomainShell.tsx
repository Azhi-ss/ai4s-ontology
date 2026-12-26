import React from 'react';
import type { AuthUser, DomainInfo } from '../types/ontology';
import { BrandLogo } from './BrandLogo';
import { AtlasSelect } from './common/AtlasSelect';
import { formatDisplayVersion, formatVersionTitle } from '../utils/versionFormat';

const GitHubIcon = () => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12" />
  </svg>
);

export type NavTabId = 'panorama' | 'atlas' | 'chat' | 'releases';

interface DomainShellProps {
  authEnabled?: boolean;
  authUser?: AuthUser | null;
  onOpenAccountModal?: () => void;
  activeNav: NavTabId;
  pendingReleaseCount: number;
  onChangeNav: (nav: NavTabId) => void;
}

interface DomainContextBarProps {
  domains: DomainInfo[];
  selectedDomainId: string;
  selectedVersion: string;
  onSelectDomain: (domainId: string) => void;
  onSelectVersion: (version: string) => void;
}

export const DomainContextBar: React.FC<DomainContextBarProps> = ({
  domains,
  selectedDomainId,
  selectedVersion,
  onSelectDomain,
  onSelectVersion,
}) => {
  const currentDomain = domains.find((d) => d.id === selectedDomainId);
  const versions = currentDomain?.release_versions?.length
    ? currentDomain.release_versions
    : selectedVersion
      ? [selectedVersion]
      : [];

  return (
    <div className="page-context-bar" aria-label="当前本体上下文">
      <span className="page-context-label">本体上下文</span>
      <div className="header-selects">
        <AtlasSelect
          ariaLabel="选择材料领域"
          testId="domain-selector"
          className="header-select"
          value={selectedDomainId}
          options={domains.map((d) => {
            const labelName =
              d.id === 'steel' || d.display_name === '钢铁'
                ? '钢铁制备与工艺'
                : d.id === 'alu' || d.display_name === '铝合金'
                  ? '铝合金制备与工艺'
                  : d.display_name;
            const displayVer = formatDisplayVersion(d.head_version);
            return {
              value: d.id,
              label: `${labelName} (${displayVer})`,
              title: formatVersionTitle(d.head_version, `${labelName} (${displayVer})`),
            };
          })}
          onChange={onSelectDomain}
        />
        <AtlasSelect
          id="version-selector"
          ariaLabel="选择发布版本"
          testId="version-selector"
          className="header-select"
          value={selectedVersion}
          options={versions.map((ver) => ({
            value: ver,
            label: formatDisplayVersion(ver),
            title: formatVersionTitle(ver),
          }))}
          onChange={onSelectVersion}
        />
      </div>
      <span className="page-context-hint">作用于当前页面的数据与图谱</span>
    </div>
  );
};

export const DomainShell: React.FC<DomainShellProps> = ({
  authEnabled = false,
  authUser = null,
  onOpenAccountModal,
  activeNav,
  pendingReleaseCount,
  onChangeNav,
}) => {
  return (
    <header className="shell-header">
      <div className="shell-left">
        <div className="brand-lockup" data-testid="brand-lockup">
          <BrandLogo size={24} className="brand-logo" />
          <span className="brand-title">AI4S Ontology</span>
        </div>
      </div>

      <nav className="nav-tabs" aria-label="工作台视图">
        <button
          type="button"
          data-testid="nav-panorama"
          className={`nav-tab ${activeNav === 'panorama' ? 'is-active' : ''}`}
          aria-current={activeNav === 'panorama' ? 'page' : undefined}
          onClick={() => onChangeNav('panorama')}
        >
          全景
        </button>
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
          智能体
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

      <div className="shell-right">
        <a
          className="shell-github-link"
          href="https://github.com/Azhi-ss/ai4s-ontology"
          target="_blank"
          rel="noopener noreferrer"
          aria-label="GitHub"
          title="GitHub 仓库"
          data-testid="header-github-link"
        >
          <GitHubIcon />
          <span>GitHub</span>
        </a>
        {authEnabled && authUser && (
          <button
            type="button"
            className="shell-account-btn"
            onClick={onOpenAccountModal}
            title="账号设置与成员管理"
          >
            <span>{authUser.display_name}</span>
            <span className="tag shell-account-role">
              {authUser.role === 'admin' ? '领域负责人' : '成员'}
            </span>
          </button>
        )}
      </div>
    </header>
  );
};
