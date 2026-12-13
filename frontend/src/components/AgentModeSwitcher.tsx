import React from 'react';
import type { AgentModeId } from '../types/ontology';

interface AgentModeSwitcherProps {
  activeMode: AgentModeId;
  onChangeMode: (mode: AgentModeId) => void;
  compact?: boolean;
  disabled?: boolean;
}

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
        <span className="agent-mode-title">知识问答</span>
        {!compact && <span className="agent-mode-sub">只读 · 断网</span>}
      </button>

      <button
        type="button"
        data-testid={compact ? 'agent-switch-builder-compact' : 'agent-switch-builder'}
        className={`agent-mode-option ${activeMode === 'builder' ? 'is-selected' : ''}`}
        aria-pressed={activeMode === 'builder'}
        disabled={disabled}
        onClick={() => onChangeMode('builder')}
      >
        <span className="agent-mode-title">建本体</span>
        {!compact && <span className="agent-mode-sub">搜文 · 上传 · 边聊边建</span>}
      </button>
    </div>
  );
};
