import React from 'react';
import type { ActorInfo, AuthUser, DomainInfo } from '../types/ontology';

export type NavTabId = 'panorama' | 'atlas' | 'chat' | 'releases';

interface DomainShellProps {
  actor: ActorInfo | string;
  authEnabled?: boolean;
  authUser?: AuthUser | null;
  onOpenAccountModal?: () => void;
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
  authEnabled = false,
  authUser = null,
  onOpenAccountModal,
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
  const showDomainControls = activeNav !== 'panorama';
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
        {showDomainControls && (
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
                  {d.id === 'steel' || d.display_name === '钢铁' ? '钢铁制备与工艺' :
                    d.id === 'alu' || d.display_name === '铝合金' ? '铝合金制备与工艺' : d.display_name} ({d.head_version})
                </option>
              ))}
            </select>
            <span className="header-scope-hint" aria-hidden="true">
              作用于下方领域图谱
            </span>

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
        )}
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

      <div className="shell-right" title={`数据仓：${dataDirName}`}>
        {authEnabled && authUser ? (
          <button
            type="button"
            onClick={onOpenAccountModal}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '3px 10px',
              fontSize: '12px',
              borderRadius: '999px',
            }}
            title="账号设置与成员管理"
          >
            <span>{authUser.display_name}</span>
            <span className="tag" style={{ fontSize: '10px', padding: '0 5px' }}>
              {authUser.role === 'admin' ? '领域负责人' : '成员'}
            </span>
          </button>
        ) : (
          <>
            <span>负责人：{actorName}</span>
            <span>·</span>
            <span>{dataDirName}</span>
          </>
        )}
      </div>
    </header>
  );
};
