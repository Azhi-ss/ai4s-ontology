import React, { useState } from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type ExtractionSessionSummary,
} from '../../types/ontology';
import {
  ChromeIconButton,
  NewChatComposeIcon,
} from '../common/ChromeIconButtons';
import {
  SessionInlineRenameInput,
  SessionPinBadge,
  SessionRowActionMenu,
} from '../common/SessionRowActionMenu';
import {
  formatBuilderModuleBadge,
  normalizeTargetModuleIds,
} from './builderTargetHelpers';
import { stripModulePrefix } from '../termHelpers';

export const SESSION_STATUS_LABELS: Record<string, string> = {
  idle: '待输入议题',
  searching: '检索候选文献中',
  awaiting_selection: '待确认选文',
  extracting: '沙箱建本体执行中',
  draft_ready: '私有草稿就绪（未入待审）',
  submitted: '已提交待审',
  failed: '上次执行未完成',
};

interface BuilderSessionSidebarProps {
  sessions: ExtractionSessionSummary[];
  activeSessionId: string | null;
  runningSessionIds?: Set<string>;
  onStartNewSessionDraft: () => void;
  onSelectSession: (sessionId: string) => void;
  onPinSession: (sessionId: string, nextPinned: boolean) => void;
  onRenameSession: (sessionId: string, nextTitle: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onCollapseSidebar?: () => void;
}

export const BuilderSessionSidebar: React.FC<BuilderSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  runningSessionIds,
  onStartNewSessionDraft,
  onSelectSession,
  onPinSession,
  onRenameSession,
  onDeleteSession,
}) => {
  const [renamingId, setRenamingId] = useState<string | null>(null);

  return (
    <aside
      className="chat-session-sidebar builder-sidebar"
      data-testid="builder-session-sidebar"
      data-agent-sidebar="true"
      aria-label="建本体会话列表"
    >
      <div className="builder-sidebar-head">
        <span className="builder-sidebar-head-title">
          历史会话
          <span className="qa-sessions-count-pill">{sessions.length}</span>
        </span>
        <ChromeIconButton
          size="sm"
          label="新建会话"
          data-testid="btn-new-builder-session"
          icon={<NewChatComposeIcon size={16} />}
          onClick={onStartNewSessionDraft}
        />
      </div>

      <div className="chat-session-list builder-session-list" data-testid="builder-session-list">
        {sessions.length === 0 ? (
          <p className="builder-sidebar-empty">还没有会话。选好目标后输入议题即可开始。</p>
        ) : (
          sessions.map((s) => {
            const selected = s.session_id === activeSessionId;
            const isRunning = Boolean(runningSessionIds?.has(s.session_id));
            const isPinned = Boolean(s.pinned);
            const isRenaming = renamingId === s.session_id;
            const modIds = normalizeTargetModuleIds(s.target_module_ids, s.target_module_id);
            const hasValidMod = modIds.length > 0;
            const modDomain =
              hasValidMod && modIds.every((m) => ATLAS_V1_MODULE_MAP[m].domain === 'epistemic')
                ? 'epistemic'
                : hasValidMod
                  ? 'ontic'
                  : null;
            const statusLabel =
              !isRunning && s.stage === 'stopped'
                ? '已停止生成'
                : (SESSION_STATUS_LABELS[s.status] ?? s.status);
            return (
              <div
                key={s.session_id}
                className={`chat-session-item builder-session-row ${selected ? 'is-selected' : ''} ${isRunning ? 'is-running' : ''} ${isPinned ? 'is-pinned' : ''}`}
                data-testid={`builder-session-item-${s.session_id}`}
                data-pinned={isPinned ? 'true' : 'false'}
              >
                {isRenaming ? (
                  <div className="session-inline-rename-wrap">
                    <SessionInlineRenameInput
                      initialValue={s.title || s.session_id}
                      sessionId={s.session_id}
                      onCommit={(nextTitle) => {
                        setRenamingId(null);
                        onRenameSession(s.session_id, nextTitle);
                      }}
                      onCancel={() => setRenamingId(null)}
                    />
                  </div>
                ) : (
                  <button
                    type="button"
                    className="chat-session-select-btn"
                    onClick={() => onSelectSession(s.session_id)}
                  >
                    <span className="builder-session-title session-title-with-pin">
                      {isPinned && <SessionPinBadge />}
                      <span className="truncate-text">
                        {stripModulePrefix(s.title) || s.session_id}
                      </span>
                    </span>
                    <span className="builder-session-sub">
                      <span
                        className={`builder-module-badge ${
                          modDomain === 'epistemic'
                            ? 'is-epistemic'
                            : hasValidMod
                              ? ''
                              : 'is-legacy'
                        }`}
                        data-testid={`builder-session-module-${s.session_id}`}
                      >
                        {formatBuilderModuleBadge(s.target_module_id, s.target_module_ids)}
                      </span>
                      <span className="builder-session-status">{statusLabel}</span>
                      {isRunning && (
                        <span
                          className="session-running-pill"
                          data-testid={`builder-session-running-${s.session_id}`}
                        >
                          <span className="session-running-dot" aria-hidden="true" />
                          生成中
                        </span>
                      )}
                    </span>
                  </button>
                )}

                {!isRenaming && (
                  <SessionRowActionMenu
                    sessionId={s.session_id}
                    sessionTitle={stripModulePrefix(s.title) || s.session_id}
                    pinned={isPinned}
                    onTogglePin={onPinSession}
                    onStartRename={(sid) => setRenamingId(sid)}
                    onDelete={onDeleteSession}
                  />
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
