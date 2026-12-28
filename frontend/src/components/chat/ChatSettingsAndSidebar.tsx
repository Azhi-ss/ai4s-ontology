import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient } from '../../api/client';
import { AtlasSelect } from '../common/AtlasSelect';
import {
  ArrowLeftIcon,
  ChromeIconButton,
  NewChatComposeIcon,
  SidebarLeftIcon,
  SidebarRightIcon,
  SlidersSettingsIcon,
} from '../common/ChromeIconButtons';
import {
  SessionInlineRenameInput,
  SessionPinBadge,
  SessionRowActionMenu,
} from '../common/SessionRowActionMenu';
import { stripModulePrefix } from '../termHelpers';
import type {
  AgentConfigStatus,
  AgentScope,
  AgentSessionSummary,
  AtlasModuleId,
} from '../../types/ontology';

export { buildQaStarterPrompts } from './qaStarterPrompts';

const DEEPSEEK_FLASH_PROVIDER = 'gpugeek';
const DEEPSEEK_FLASH_MODEL = 'DeepSeek-V4.1-Flash-1017';

export function useAgentConfigState() {
  const [agentConfig, setAgentConfig] = useState<AgentConfigStatus | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [cfgMode, setCfgMode] = useState<string>('auto');
  const [cfgCandidateId, setCfgCandidateId] = useState<string>('');
  const [cfgBaseUrl, setCfgBaseUrl] = useState<string>('');
  const [cfgModel, setCfgModel] = useState<string>('');
  const [cfgApiKey, setCfgApiKey] = useState<string>('');
  const [cfgBusy, setCfgBusy] = useState(false);
  const [cfgMsg, setCfgMsg] = useState<string | null>(null);

  const loadConfig = useCallback(async () => {
    try {
      const cfg = await apiClient.getAgentConfig();
      setAgentConfig(cfg);
      const isDeepSeekFlash =
        cfg.mode === 'pi_candidate' &&
        cfg.provider_id === DEEPSEEK_FLASH_PROVIDER &&
        cfg.model === DEEPSEEK_FLASH_MODEL;
      setCfgMode(isDeepSeekFlash ? 'deepseek_flash' : cfg.mode || 'auto');
      if (cfg.provider_id && cfg.model) {
        setCfgCandidateId(`${cfg.provider_id}:${cfg.model}`);
      } else if (cfg.candidate_models.length > 0) {
        setCfgCandidateId(cfg.candidate_models[0].id);
      }
      if (cfg.base_url && cfg.mode === 'custom') setCfgBaseUrl(cfg.base_url);
      if (cfg.model && cfg.mode === 'custom') setCfgModel(cfg.model);
    } catch {
      // Ignore config read failure
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    setCfgBusy(true);
    setCfgMsg(null);
    try {
      let payload: {
        mode: string;
        provider_id?: string | null;
        model?: string | null;
        base_url?: string | null;
        api_key?: string | null;
      } = { mode: cfgMode };
      if (cfgMode === 'deepseek_flash') {
        const matched = agentConfig?.candidate_models.find(
          (c) =>
            c.provider_id === DEEPSEEK_FLASH_PROVIDER && c.model === DEEPSEEK_FLASH_MODEL,
        );
        if (!matched) throw new Error('本机尚未配置 GpuGeek DeepSeek Flash 密钥');
        payload = {
          mode: 'pi_candidate',
          provider_id: matched.provider_id,
          model: matched.model,
        };
      } else if (cfgMode === 'pi_candidate' && cfgCandidateId) {
        const matched = agentConfig?.candidate_models.find((c) => c.id === cfgCandidateId);
        if (matched) {
          payload = {
            mode: 'pi_candidate',
            provider_id: matched.provider_id,
            model: matched.model,
          };
        }
      } else if (cfgMode === 'custom') {
        payload = {
          mode: 'custom',
          base_url: cfgBaseUrl.trim(),
          model: cfgModel.trim() || 'gpt-4o-mini',
          api_key: cfgApiKey.trim() || undefined,
        };
      }
      const updated = await apiClient.updateAgentConfig(payload);
      setAgentConfig(updated);
      setCfgApiKey('');
      setCfgMsg(
        updated.online
          ? `已切换至在线模型：${updated.model}`
          : '已切换至沙箱离线确定性回退引擎',
      );
      setShowSettings(false);
    } catch (err) {
      setCfgMsg(err instanceof Error ? err.message : '保存模型配置失败');
    } finally {
      setCfgBusy(false);
    }
  };

  return {
    agentConfig,
    loadConfig,
    showSettings,
    setShowSettings,
    cfgMode,
    setCfgMode,
    cfgCandidateId,
    setCfgCandidateId,
    cfgBaseUrl,
    setCfgBaseUrl,
    cfgModel,
    setCfgModel,
    cfgApiKey,
    setCfgApiKey,
    cfgBusy,
    cfgMsg,
    handleSaveConfig,
  };
}

export function normalizeSessionScopes(session: {
  scopes?: AgentScope[];
  domain_id?: string;
  version?: string;
  module_id?: AtlasModuleId | '';
}): AgentScope[] {
  const sessionFallbackMod =
    typeof session.module_id === 'string' && session.module_id.trim()
      ? (session.module_id.trim() as AtlasModuleId)
      : '';
  if (Array.isArray(session.scopes) && session.scopes.length > 0) {
    const out: AgentScope[] = [];
    const seen = new Set<string>();
    for (const s of session.scopes) {
      const did = (s.domain_id || '').trim();
      const ver = (s.version || '').trim();
      const mod =
        ((s.module_id || '').trim() as AtlasModuleId | '') ||
        (session.scopes.length === 1 ? sessionFallbackMod : '');
      if (!did) continue;
      const key = `${did}@${ver}#${mod}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(
        mod
          ? { domain_id: did, version: ver, module_id: mod }
          : { domain_id: did, version: ver },
      );
    }
    if (out.length > 0) return out;
  }
  if (session.domain_id) {
    return [
      sessionFallbackMod
        ? {
            domain_id: session.domain_id,
            version: session.version ?? '',
            module_id: sessionFallbackMod,
          }
        : { domain_id: session.domain_id, version: session.version ?? '' },
    ];
  }
  return [];
}

interface ChatModelSettingsFormProps {
  agentConfig: AgentConfigStatus | null;
  cfgMode: string;
  cfgCandidateId: string;
  cfgBaseUrl: string;
  cfgModel: string;
  cfgApiKey: string;
  cfgBusy: boolean;
  cfgMsg: string | null;
  onChangeCfgMode: (mode: string) => void;
  onChangeCfgCandidateId: (id: string) => void;
  onChangeCfgBaseUrl: (url: string) => void;
  onChangeCfgModel: (model: string) => void;
  onChangeCfgApiKey: (key: string) => void;
  onSaveConfig: (e: React.FormEvent) => void;
  onClose: () => void;
}

export const ChatModelSettingsForm: React.FC<ChatModelSettingsFormProps> = ({
  agentConfig,
  cfgMode,
  cfgCandidateId,
  cfgBaseUrl,
  cfgModel,
  cfgApiKey,
  cfgBusy,
  cfgMsg,
  onChangeCfgMode,
  onChangeCfgCandidateId,
  onChangeCfgBaseUrl,
  onChangeCfgModel,
  onChangeCfgApiKey,
  onSaveConfig,
  onClose,
}) => {
  const formRef = useRef<HTMLFormElement | null>(null);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    const handlePointerDown = (e: PointerEvent) => {
      const target = e.target;
      if (!(target instanceof Element)) return;
      if (formRef.current?.contains(target)) return;
      if (target.closest('[data-atlas-select-portal="true"]')) return;
      if (target.closest('[data-testid="btn-agent-settings"]')) return;
      onClose();
    };
    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('pointerdown', handlePointerDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('pointerdown', handlePointerDown);
    };
  }, [onClose]);

  return (
    <form
      ref={formRef}
      className="surface-pane pane-divider-top form-grid"
      data-testid="agent-settings-panel"
      onSubmit={onSaveConfig}
    >
      <div className="row-wrap agent-model-settings-row">
        <div className="field-group agent-model-field">
          <label className="field-label" htmlFor="agent-mode-select">
            推理模式（沙箱始终强制开启）
          </label>
          <AtlasSelect
            id="agent-mode-select"
            ariaLabel="推理模式"
            fullWidth
            value={cfgMode}
            options={[
              { value: 'auto', label: '自动探测本机 OpenAI 配置' },
              { value: 'deepseek_flash', label: 'DeepSeek-V4.1-Flash-1017（GpuGeek）' },
              { value: 'pi_candidate', label: '选择本机已配置候选模型' },
              { value: 'custom', label: '自定义 OpenAI 兼容接口' },
              { value: 'offline', label: '仅使用沙箱离线工具回退' },
            ]}
            onChange={onChangeCfgMode}
          />
        </div>

        {cfgMode === 'pi_candidate' &&
          (agentConfig?.candidate_models?.length ?? 0) > 0 && (
            <div className="field-group agent-model-field">
              <label className="field-label" htmlFor="agent-candidate-select">
                候选模型
              </label>
              <AtlasSelect
                id="agent-candidate-select"
                ariaLabel="候选模型"
                fullWidth
                value={cfgCandidateId}
                options={agentConfig!.candidate_models.map((c) => ({
                  value: c.id,
                  label: c.label,
                }))}
                onChange={onChangeCfgCandidateId}
              />
            </div>
          )}
      </div>

      {cfgMode === 'custom' && (
        <div className="row-wrap">
          <div className="field-group" style={{ flex: '2 1 220px' }}>
            <label className="field-label" htmlFor="agent-base-url">
              Base URL
            </label>
            <input
              id="agent-base-url"
              type="text"
              value={cfgBaseUrl}
              onChange={(e) => onChangeCfgBaseUrl(e.target.value)}
              placeholder="https://api.example.com/v1"
            />
          </div>
          <div className="field-group" style={{ flex: '1 1 180px' }}>
            <label className="field-label" htmlFor="agent-custom-model">
              Model ID
            </label>
            <input
              id="agent-custom-model"
              type="text"
              value={cfgModel}
              onChange={(e) => onChangeCfgModel(e.target.value)}
              placeholder="DeepSeek-V4.1-Flash-1017"
            />
          </div>
          <div className="field-group" style={{ flex: '2 1 220px' }}>
            <label className="field-label" htmlFor="agent-custom-key">
              API Key（0600 隔离保存，永不进入沙箱或前端）
            </label>
            <input
              id="agent-custom-key"
              type="password"
              value={cfgApiKey}
              onChange={(e) => onChangeCfgApiKey(e.target.value)}
              placeholder="留空则保留已存密钥"
            />
          </div>
        </div>
      )}

      {cfgMsg && <p className="meta-text">{cfgMsg}</p>}
      <div className="row-wrap">
        <button type="submit" disabled={cfgBusy}>
          {cfgBusy ? '正在保存…' : '保存设置'}
        </button>
        <button type="button" onClick={onClose}>
          收起
        </button>
      </div>
    </form>
  );
};

interface ChatSessionSidebarProps {
  sessions: AgentSessionSummary[];
  activeSessionId: string | null;
  streamingSessionIds?: Set<string>;
  onStartNewDraft: () => void;
  onSelectSession: (sessionId: string) => void;
  onPinSession: (sessionId: string, nextPinned: boolean) => void;
  onRenameSession: (sessionId: string, nextTitle: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onCollapseSidebar?: () => void;
  formatCompactScopes: (scopes: AgentScope[]) => string;
}

export const ChatSessionSidebar: React.FC<ChatSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  streamingSessionIds,
  onStartNewDraft,
  onSelectSession,
  onPinSession,
  onRenameSession,
  onDeleteSession,
  formatCompactScopes,
}) => {
  const [renamingId, setRenamingId] = useState<string | null>(null);

  return (
    <aside
      className="chat-session-sidebar"
      data-testid="chat-session-sidebar"
      data-agent-sidebar="true"
      aria-label="会话列表"
    >
      <div className="qa-sidebar-head">
        <span className="qa-sidebar-head-title">
          历史会话
          <span className="qa-sessions-count-pill">{sessions.length}</span>
        </span>
        <ChromeIconButton
          size="sm"
          label="新建对话"
          data-testid="btn-new-session"
          icon={<NewChatComposeIcon size={16} />}
          onClick={onStartNewDraft}
        />
      </div>

      <div className="chat-session-list" data-testid="chat-session-list">
        {sessions.length === 0 ? (
          <p className="meta-text">
            暂无历史会话，选择领域知识库并提问即可开始（跨领域历史会话全部保留在此）。
          </p>
        ) : (
          sessions.map((s) => {
            const selected = s.session_id === activeSessionId;
            const isRunning = Boolean(streamingSessionIds?.has(s.session_id));
            const isPinned = Boolean(s.pinned);
            const isRenaming = renamingId === s.session_id;
            const sessionScopes = normalizeSessionScopes(s);
            return (
              <div
                key={s.session_id}
                className={`chat-session-item ${selected ? 'is-selected' : ''} ${isRunning ? 'is-running' : ''} ${isPinned ? 'is-pinned' : ''}`}
                data-testid={`chat-session-item-${s.session_id}`}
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
                    <div className="chat-session-btn-body">
                      <div className="chat-session-title-row">
                        <span
                          className="session-title-with-pin wrap-anywhere"
                          style={{ fontWeight: selected ? 600 : 400 }}
                        >
                          {isPinned && <SessionPinBadge />}
                          <span>{stripModulePrefix(s.title) || s.session_id}</span>
                        </span>
                        {isRunning && (
                          <span
                            className="session-running-pill"
                            data-testid={`qa-session-running-${s.session_id}`}
                          >
                            <span className="session-running-dot" aria-hidden="true" />
                            回答中
                          </span>
                        )}
                      </div>
                      <span
                        className="chat-session-scope-badge wrap-anywhere"
                        data-testid={`chat-session-scope-${s.session_id}`}
                      >
                        {formatCompactScopes(sessionScopes)}
                      </span>
                      {(s.created_by_name || s.created_by) && (
                        <span className="meta-text" style={{ fontSize: '11px' }}>
                          创建人：{s.created_by_name || s.created_by}
                        </span>
                      )}
                    </div>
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

export interface ChatWorkspaceHeaderProps {
  showSessionCol: boolean;
  showCanvas: boolean;
  inConversation: boolean;
  sessionCount: number;
  showSettings: boolean;
  webSearchEnabled: boolean;
  toolbarScopeSummary: string;
  agentConfig: AgentConfigStatus | null;
  onBackToAgents?: () => void;
  onToggleSessionCol: () => void;
  onToggleCanvas: () => void;
  onStartNewDraft: () => void;
  onToggleSettings: () => void;
}

export const ChatWorkspaceHeader: React.FC<ChatWorkspaceHeaderProps> = ({
  showSessionCol,
  showCanvas,
  inConversation,
  sessionCount,
  showSettings,
  webSearchEnabled,
  toolbarScopeSummary,
  agentConfig,
  onBackToAgents,
  onToggleSessionCol,
  onToggleCanvas,
  onStartNewDraft,
  onToggleSettings,
}) => (
  <div
    className="surface-toolbar qa-atlas-toolbar agent-hub-toolbar"
    data-testid="agent-hub-toolbar"
  >
    <div className="agent-hub-toolbar-left">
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
        data-testid="btn-toggle-session-col"
        active={showSessionCol}
        aria-expanded={showSessionCol}
        label={showSessionCol ? '收起历史会话侧栏' : '展开历史会话侧栏'}
        badge={!showSessionCol && sessionCount > 0 ? sessionCount : null}
        icon={<SidebarLeftIcon open={showSessionCol} />}
        onClick={onToggleSessionCol}
      />
      {!showSessionCol && (
        <ChromeIconButton
          data-testid="btn-new-session"
          label="新建对话"
          icon={<NewChatComposeIcon />}
          onClick={onStartNewDraft}
        />
      )}
      <span className="chrome-toolbar-divider" aria-hidden="true" />
      <h2 className="qa-toolbar-title agent-hub-toolbar-title">知识问答</h2>
      <span
        className="tag agent-hub-tag-primary qa-toolbar-scope-summary"
        data-testid="qa-toolbar-scope-summary"
        title={toolbarScopeSummary}
      >
        {toolbarScopeSummary}
      </span>
    </div>

    <div className="agent-hub-toolbar-right">
      <span className="tag agent-hub-tag-sandbox" data-testid="agent-sandbox-status">
        {agentConfig?.sandbox?.available
          ? `沙箱已启用 (${agentConfig.sandbox.backend})`
          : `沙箱：${agentConfig?.sandbox?.label ?? '检测中…'}`}
      </span>
      <span className="tag agent-hub-tag-secondary" data-testid="agent-model-status">
        {agentConfig?.online ? `模型：${agentConfig.model}` : '离线沙箱引擎'}
      </span>
      <details className="qa-runtime-details agent-hub-tag-secondary">
        <summary className="tag qa-runtime-summary">
          {webSearchEnabled ? '馆藏优先 · 联网' : '只读馆藏 · 离线'}
        </summary>
        <div className="qa-runtime-details-body">
          <strong>运行环境</strong>
          <span className="meta-text">
            {webSearchEnabled
              ? '沙箱只读访问锁定领域文献，馆藏未覆盖处经受控回环桥检索开放学术与技术网页（不自动入库）'
              : '沙箱严格断网，100% 仅基于当前已锁定领域的入库馆藏文献作答'}
          </span>
        </div>
      </details>
      <ChromeIconButton
        data-testid="btn-agent-settings"
        active={showSettings}
        accentActive
        aria-expanded={showSettings}
        label="模型与检索设置"
        icon={<SlidersSettingsIcon />}
        onClick={onToggleSettings}
      />
      {inConversation && (
        <ChromeIconButton
          data-testid="btn-toggle-qa-canvas"
          active={showCanvas}
          aria-expanded={showCanvas}
          label={showCanvas ? '收起右侧证据画板' : '展开右侧证据画板'}
          icon={<SidebarRightIcon open={showCanvas} />}
          onClick={onToggleCanvas}
        />
      )}
    </div>
  </div>
);
