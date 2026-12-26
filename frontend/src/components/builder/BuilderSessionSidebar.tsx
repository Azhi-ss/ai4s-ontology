import React from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type ExtractionSessionSummary,
} from '../../types/ontology';
import {
  ChromeIconButton,
  CloseModalIcon,
  NewChatComposeIcon,
} from '../common/ChromeIconButtons';
import { formatBuilderModuleBadge, isValidAtlasModule } from './builderTargetHelpers';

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
  onDeleteSession: (sessionId: string) => void;
  onCollapseSidebar?: () => void;
}

export const BuilderSessionSidebar: React.FC<BuilderSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  runningSessionIds,
  onStartNewSessionDraft,
  onSelectSession,
  onDeleteSession,
}) => {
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
            const modId = s.target_module_id;
            const hasValidMod = Boolean(modId && isValidAtlasModule(modId));
            const modDomain = hasValidMod
              ? ATLAS_V1_MODULE_MAP[modId as keyof typeof ATLAS_V1_MODULE_MAP].domain
              : null;
            const statusLabel =
              !isRunning && s.stage === 'stopped'
                ? '已停止生成'
                : (SESSION_STATUS_LABELS[s.status] ?? s.status);
            return (
              <div
                key={s.session_id}
                className={`chat-session-item builder-session-row ${selected ? 'is-selected' : ''} ${isRunning ? 'is-running' : ''}`}
                data-testid={`builder-session-item-${s.session_id}`}
              >
                <button
                  type="button"
                  className="chat-session-select-btn"
                  onClick={() => onSelectSession(s.session_id)}
                >
                  <span className="builder-session-title">{s.title || s.session_id}</span>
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
                      {formatBuilderModuleBadge(modId)}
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
                <ChromeIconButton
                  size="sm"
                  className="chrome-row-delete builder-session-delete"
                  data-testid={`btn-delete-builder-session-${s.session_id}`}
                  label={`删除建本体会话 ${s.title}`}
                  icon={<CloseModalIcon size={14} />}
                  onClick={() => onDeleteSession(s.session_id)}
                />
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
