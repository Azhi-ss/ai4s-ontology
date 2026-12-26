import React from 'react';
import {
  ArrowLeftIcon,
  ChromeIconButton,
  NewChatComposeIcon,
  SidebarLeftIcon,
  SidebarRightIcon,
} from '../common/ChromeIconButtons';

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
          className="chrome-ghost-action"
          data-testid="btn-back-to-agents"
          aria-label="返回智能体广场"
          title="返回智能体广场"
          onClick={onBackToAgents}
        >
          <ArrowLeftIcon size={15} />
          <span>智能体</span>
        </button>
      )}
      <ChromeIconButton
        data-testid="btn-toggle-builder-sessions"
        active={showSessionCol}
        aria-expanded={showSessionCol}
        label={showSessionCol ? '收起建本体会话栏' : '展开建本体会话栏'}
        icon={<SidebarLeftIcon open={showSessionCol} />}
        onClick={onToggleSessionCol}
      />
      {!showSessionCol && (
        <ChromeIconButton
          data-testid="btn-new-builder-session"
          label="新建会话"
          icon={<NewChatComposeIcon />}
          onClick={onStartNewSessionDraft}
        />
      )}
      <span className="chrome-toolbar-divider" aria-hidden="true" />
      <h2 className="builder-toolbar-title">建本体</h2>
      {statusLabel && (
        <span className="builder-toolbar-status" data-testid="builder-toolbar-status">
          {statusLabel}
        </span>
      )}
    </div>

    <div className="builder-toolbar-right">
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
      <ChromeIconButton
        data-testid="btn-toggle-builder-canvas"
        active={showCanvas}
        aria-expanded={showCanvas}
        label={showCanvas ? '收起右侧成果工作台' : '展开右侧成果工作台'}
        icon={<SidebarRightIcon open={showCanvas} />}
        onClick={onToggleCanvas}
      />
    </div>
  </div>
);
