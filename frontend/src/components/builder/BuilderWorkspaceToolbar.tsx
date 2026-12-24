import React from 'react';

export interface BuilderToolbarSubmitAction {
  disabled: boolean;
  busy: boolean;
  onClick: () => void;
}

interface BuilderWorkspaceToolbarProps {
  showSessionCol: boolean;
  showCanvas: boolean;
  statusLabel: string | null;
  onBackToAgents?: () => void;
  onStartNewSessionDraft: () => void;
  onToggleSessionCol: () => void;
  onToggleCanvas: () => void;
  submitDraft?: BuilderToolbarSubmitAction | null;
  submittedDraft?: { onClick: () => void } | null;
}

export const BuilderWorkspaceToolbar: React.FC<BuilderWorkspaceToolbarProps> = ({
  showSessionCol,
  showCanvas,
  statusLabel,
  onBackToAgents,
  onStartNewSessionDraft,
  onToggleSessionCol,
  onToggleCanvas,
  submitDraft,
  submittedDraft,
}) => (
  <div className="builder-toolbar" data-testid="agent-hub-toolbar">
    <div className="builder-toolbar-left">
      {onBackToAgents && (
        <button
          type="button"
          className="btn-ghost builder-back-btn"
          data-testid="btn-back-to-agents"
          onClick={onBackToAgents}
        >
          ← 返回智能体
        </button>
      )}
      <h2 className="builder-toolbar-title">建本体</h2>
      {statusLabel && (
        <span className="builder-toolbar-status" data-testid="builder-toolbar-status">
          {statusLabel}
        </span>
      )}
    </div>

    <div className="builder-toolbar-right">
      {!showSessionCol && (
        <button
          type="button"
          className="btn-ghost builder-toolbar-ghost"
          data-testid="btn-new-builder-session"
          onClick={onStartNewSessionDraft}
        >
          + 新建会话
        </button>
      )}
      <button
        type="button"
        className="btn-ghost builder-toolbar-ghost"
        data-testid="btn-toggle-builder-sessions"
        aria-expanded={showSessionCol}
        aria-label={showSessionCol ? '收起会话栏' : '展开会话栏'}
        title={showSessionCol ? '收起会话栏' : '展开会话栏'}
        onClick={onToggleSessionCol}
      >
        侧栏
      </button>
      <button
        type="button"
        className={`btn-ghost builder-toolbar-ghost ${showCanvas ? 'is-selected' : ''}`}
        data-testid="btn-toggle-builder-canvas"
        aria-expanded={showCanvas}
        aria-label={showCanvas ? '收起成果工作台' : '展开成果工作台'}
        title={showCanvas ? '收起成果工作台' : '展开成果工作台'}
        onClick={onToggleCanvas}
      >
        成果
      </button>
      {submitDraft ? (
        <button
          type="button"
          className="btn-primary builder-toolbar-primary"
          data-testid="btn-submit-session-draft"
          disabled={submitDraft.disabled}
          onClick={submitDraft.onClick}
        >
          {submitDraft.busy ? '校验并提交中…' : '提交为待审草稿'}
        </button>
      ) : submittedDraft ? (
        <button
          type="button"
          className="builder-toolbar-primary"
          data-testid="btn-goto-submitted-draft"
          onClick={submittedDraft.onClick}
        >
          前往变更与发版审定
        </button>
      ) : null}
    </div>
  </div>
);
