import React from 'react';
import type { AgentModeId } from '../../types/ontology';
import { AgentModeSwitcher } from '../AgentModeSwitcher';

interface BuilderWorkspaceToolbarProps {
  showSessionCol: boolean;
  showCanvas: boolean;
  statusLabel: string | null;
  onSwitchAgentMode: (mode: AgentModeId) => void;
  onStartNewSessionDraft: () => void;
  onToggleSessionCol: () => void;
  onToggleCanvas: () => void;
}

export const BuilderWorkspaceToolbar: React.FC<BuilderWorkspaceToolbarProps> = ({
  showSessionCol,
  showCanvas,
  statusLabel,
  onSwitchAgentMode,
  onStartNewSessionDraft,
  onToggleSessionCol,
  onToggleCanvas,
}) => (
  <div
    className="surface-toolbar qa-atlas-toolbar agent-hub-toolbar"
    data-testid="agent-hub-toolbar"
  >
    <div className="agent-hub-toolbar-left">
      {!showSessionCol && (
        <AgentModeSwitcher
          activeMode="builder"
          onChangeMode={onSwitchAgentMode}
          compact
        />
      )}
      {!showSessionCol && (
        <button
          type="button"
          className="qa-toolbar-new-btn"
          data-testid="btn-new-builder-session"
          onClick={onStartNewSessionDraft}
        >
          新建建模会话
        </button>
      )}
      <h2 className="qa-toolbar-title agent-hub-toolbar-title">建本体</h2>
      <span className="tag agent-hub-tag-primary">搜文 · 上传 · 边聊边建</span>
      <span className="tag agent-hub-tag-sandbox">Seatbelt 受控白名单沙箱</span>
      {statusLabel && (
        <span
          className="tag agent-hub-tag-secondary"
          data-testid="builder-toolbar-status"
        >
          {statusLabel}
        </span>
      )}
    </div>

    <div className="agent-hub-toolbar-right">
      <button
        type="button"
        data-testid="btn-toggle-builder-sessions"
        className={`qa-sessions-drawer-btn agent-hub-toolbar-btn ${showSessionCol ? 'is-open' : ''}`}
        aria-expanded={showSessionCol}
        onClick={onToggleSessionCol}
      >
        {showSessionCol ? '收起会话栏' : '展开会话栏'}
      </button>
      <button
        type="button"
        data-testid="btn-toggle-builder-canvas"
        className={`agent-hub-toolbar-btn ${showCanvas ? 'is-selected' : ''}`}
        onClick={onToggleCanvas}
      >
        {showCanvas ? '收起成果工作台' : '展开成果工作台'}
      </button>
    </div>
  </div>
);
