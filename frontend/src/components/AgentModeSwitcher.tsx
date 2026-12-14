import React from 'react';
import type { AgentModeId } from '../types/ontology';

interface AgentModeSwitcherProps {
  activeMode: AgentModeId;
  onChangeMode: (mode: AgentModeId) => void;
  compact?: boolean;
  disabled?: boolean;
}

const QaIcon = () => (
  <svg
    className="agent-mode-icon"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M20 15a3 3 0 0 1-3 3H9l-5 3v-6a3 3 0 0 1-1-2V7a3 3 0 0 1 3-3h11a3 3 0 0 1 3 3Z" />
    <path d="M9.6 9a2.4 2.4 0 0 1 4.7.7c0 1.8-2.3 2-2.3 3.3" />
    <path d="M12 15.5h.01" />
  </svg>
);

const BuilderIcon = () => (
  <svg
    className="agent-mode-icon"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <rect x="9" y="3" width="6" height="6" rx="1.5" />
    <rect x="3" y="15" width="6" height="6" rx="1.5" />
    <rect x="15" y="15" width="6" height="6" rx="1.5" />
    <path d="M12 9v3M6 15v-3h12v3" />
  </svg>
);

export const AgentModeSwitcher: React.FC<AgentModeSwitcherProps> = ({
  activeMode,
  onChangeMode,
  compact = false,
  disabled = false,
}) => {
  return (
    <div
      className={`agent-mode-switcher ${compact ? 'is-compact' : ''}`}
      data-testid={compact ? 'agent-mode-switcher-compact' : 'agent-mode-switcher'}
      role="group"
      aria-label="智能体切换器"
    >
      <button
        type="button"
        data-testid={compact ? 'agent-switch-qa-compact' : 'agent-switch-qa'}
        className={`agent-mode-option ${activeMode === 'qa' ? 'is-selected' : ''}`}
        aria-pressed={activeMode === 'qa'}
        disabled={disabled}
        onClick={() => onChangeMode('qa')}
      >
        <QaIcon />
        <span className="agent-mode-title">知识问答</span>
      </button>

      <button
        type="button"
        data-testid={compact ? 'agent-switch-builder-compact' : 'agent-switch-builder'}
        className={`agent-mode-option ${activeMode === 'builder' ? 'is-selected' : ''}`}
        aria-pressed={activeMode === 'builder'}
        disabled={disabled}
        onClick={() => onChangeMode('builder')}
      >
        <BuilderIcon />
        <span className="agent-mode-title">建本体</span>
      </button>
    </div>
  );
};
