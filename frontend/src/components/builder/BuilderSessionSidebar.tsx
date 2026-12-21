import React from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type AgentModeId,
  type ExtractionSessionSummary,
} from '../../types/ontology';
import { AgentModeSwitcher } from '../AgentModeSwitcher';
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
  onSwitchAgentMode: (mode: AgentModeId) => void;
  onStartNewSessionDraft: () => void;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession: (sessionId: string) => void;
}

export const BuilderSessionSidebar: React.FC<BuilderSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  runningSessionIds,
  onSwitchAgentMode,
  onStartNewSessionDraft,
  onSelectSession,
  onDeleteSession,
}) => {
  return (
    <aside
      className="chat-session-sidebar"
      data-testid="builder-session-sidebar"
      data-agent-sidebar="true"
      aria-label="建本体会话列表"
    >
      <AgentModeSwitcher
        activeMode="builder"
        onChangeMode={onSwitchAgentMode}
      />

      <button
        type="button"
        data-testid="btn-new-builder-session"
        onClick={onStartNewSessionDraft}
      >
        新建建模会话
      </button>

      <div className="chat-session-list" data-testid="builder-session-list">
        {sessions.length === 0 ? (
          <p className="meta-text">
            暂无建本体会话，选定上方建模目标并输入议题（或上传论文）即可边聊边建。
          </p>
        ) : (
          sessions.map((s) => {
            const selected = s.session_id === activeSessionId;
            const isRunning = Boolean(runningSessionIds?.has(s.session_id));
            const modId = s.target_module_id;
            const hasValidMod = Boolean(modId && isValidAtlasModule(modId));
            const modDomain = hasValidMod
              ? ATLAS_V1_MODULE_MAP[modId as keyof typeof ATLAS_V1_MODULE_MAP].domain
              : null;
            const modeBadge =
              s.mode === 'cold_start'
                ? `冷启动 · ${s.domain_name || s.domain_id || '新领域'}`
                : `增量 · ${s.domain_name || s.domain_id} @ ${s.baseline_version}`;
            return (
              <div
                key={s.session_id}
                className={`chat-session-item ${selected ? 'is-selected' : ''} ${isRunning ? 'is-running' : ''}`}
                data-testid={`builder-session-item-${s.session_id}`}
              >
                <button
                  type="button"
                  className="chat-session-select-btn"
                  onClick={() => onSelectSession(s.session_id)}
                >
                  <div className="chat-session-btn-body">
                    <div className="chat-session-title-row">
                      <span
                        className="wrap-anywhere"
                        style={{ fontWeight: selected ? 600 : 400 }}
                      >
                        {s.title || s.session_id}
                      </span>
                      {isRunning && (
                        <span
                          className="session-running-pill"
                          data-testid={`builder-session-running-${s.session_id}`}
                        >
                          <span className="session-running-dot" aria-hidden="true" />
                          生成中
                        </span>
                      )}
                    </div>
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
                    <span className="chat-session-scope-badge wrap-anywhere">
                      {modeBadge}
                    </span>
                    <span className="meta-text">
                      {SESSION_STATUS_LABELS[s.status] ?? s.status}
                      {s.added_terms_count > 0 ? ` · +${s.added_terms_count} 项` : ''}
                      {s.created_by ? ` · ${s.created_by}` : ''}
                    </span>
                  </div>
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  data-testid={`btn-delete-builder-session-${s.session_id}`}
                  aria-label={`删除建本体会话 ${s.title}`}
                  onClick={() => onDeleteSession(s.session_id)}
                  style={{ padding: '2px 8px' }}
                >
                  ×
                </button>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
