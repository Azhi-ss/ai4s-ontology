import React, { useCallback, useEffect, useState } from 'react';
import { apiClient } from '../../api/client';
import {
  ATLAS_V1_MODULE_MAP,
  type AgentConfigStatus,
  type AgentModeId,
  type AgentScope,
  type AgentSessionSummary,
  type AtlasModuleId,
  type DomainInfo,
} from '../../types/ontology';
import { AgentModeSwitcher } from '../AgentModeSwitcher';

export function buildQaStarterPrompts(opts: {
  selectedScopes: AgentScope[];
  domains: DomainInfo[];
  domainId: string;
  fallbackDomainName?: string;
}): string[] {
  const { selectedScopes, domains, domainId, fallbackDomainName } = opts;
  const resolveDisplayName = (did: string): string => {
    const found = domains.find((d) => d.id === did);
    if (found?.display_name) return found.display_name;
    if (did === domainId && fallbackDomainName) return fallbackDomainName;
    return did;
  };
  if (selectedScopes.length > 1) {
    const names = selectedScopes
      .map((s) => resolveDisplayName(s.domain_id).trim())
      .filter(Boolean);
    const joinedNames =
      names.length === 0
        ? '已选材料领域'
        : names.length === 2
          ? names.join('与')
          : names.join('、');
    return [
      `对比${joinedNames}的核心制备加工工序流程、关键设备及工艺控制条件`,
      `对比${joinedNames}中热处理或烧结工艺对微观组织演化与关键性能指标的影响`,
      `对比${joinedNames}的常见缺陷或杂质来源、表征检测方法与质量验收判据`,
    ];
  }
  const primaryScope = selectedScopes[0];
  const primaryDid = primaryScope?.domain_id ?? domainId;
  const targetName = resolveDisplayName(primaryDid).trim() || '当前材料';
  const primaryMod =
    primaryScope?.module_id && primaryScope.module_id in ATLAS_V1_MODULE_MAP
      ? ATLAS_V1_MODULE_MAP[primaryScope.module_id as AtlasModuleId]
      : null;
  const domainMeta = domains.find((d) => d.id === primaryDid);
  const curated = (domainMeta?.suggested_questions ?? [])
    .map((q) => q.trim())
    .filter(Boolean);
  if (primaryMod) {
    const modPrompts = [
      `围绕${targetName}「${primaryMod.id} ${primaryMod.name}」模块的核心概念、边界与关键指标有哪些馆藏依据？`,
      `${targetName}${primaryMod.name}的关键约束、典型参数窗口与上下游接口如何界定？`,
      `对比${targetName}${primaryMod.name}中常见异常现象与馆藏文献给出的控制依据`,
    ];
    const explicitModQuestions = (
      domainMeta?.module_suggested_questions?.[primaryMod.id] ?? []
    )
      .map((q) => q.trim())
      .filter(Boolean);
    const modIdRegex = new RegExp(`\\b${primaryMod.id}\\b`, 'i');
    const matchedCurated = curated.filter(
      (q) => modIdRegex.test(q) || q.includes(primaryMod.name),
    );
    const moduleQuestions =
      explicitModQuestions.length > 0 ? explicitModQuestions : matchedCurated;
    if (moduleQuestions.length > 0) {
      const paddedMod = moduleQuestions.slice(0, 3);
      for (const mp of modPrompts) {
        if (paddedMod.length >= 3) break;
        if (!paddedMod.includes(mp)) paddedMod.push(mp);
      }
      return paddedMod;
    }
    if (curated.length >= 3) {
      return curated.slice(0, 3);
    }
    if (curated.length > 0) {
      const padded = [...curated];
      for (const mp of modPrompts) {
        if (padded.length >= 3) break;
        if (!padded.includes(mp)) padded.push(mp);
      }
      return padded;
    }
    return modPrompts;
  }
  if (curated.length >= 3) {
    return curated.slice(0, 3);
  }
  const fallbackPrompts = [
    `${targetName}生产制备的核心工序如何前后衔接并配置关键设备与工艺控制参数？`,
    `${targetName}的关键热加工或合成工艺条件如何调控微观组织结构与核心性能指标？`,
    `${targetName}常见缺陷或杂质有哪些表征检测方法、工艺成因与质量控制措施？`,
  ];
  if (curated.length > 0) {
    const padded = [...curated];
    for (const fb of fallbackPrompts) {
      if (padded.length >= 3) break;
      if (!padded.includes(fb)) padded.push(fb);
    }
    return padded;
  }
  return fallbackPrompts;
}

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
  return (
    <form
      className="surface-pane pane-divider-top form-grid"
      data-testid="agent-settings-panel"
      onSubmit={onSaveConfig}
    >
      <div className="row-wrap agent-model-settings-row">
        <div className="field-group agent-model-field">
          <label className="field-label" htmlFor="agent-mode-select">
            推理模式（沙箱始终强制开启）
          </label>
          <select
            id="agent-mode-select"
            value={cfgMode}
            onChange={(e) => onChangeCfgMode(e.target.value)}
          >
            <option value="auto">自动探测本机 OpenAI 配置</option>
            <option value="deepseek_flash">DeepSeek-V4.1-Flash-1017（GpuGeek）</option>
            <option value="pi_candidate">选择本机已配置候选模型</option>
            <option value="custom">自定义 OpenAI 兼容接口</option>
            <option value="offline">仅使用沙箱离线工具回退</option>
          </select>
        </div>

        {cfgMode === 'pi_candidate' &&
          (agentConfig?.candidate_models?.length ?? 0) > 0 && (
            <div className="field-group agent-model-field">
              <label className="field-label" htmlFor="agent-candidate-select">
                候选模型
              </label>
              <select
                id="agent-candidate-select"
                value={cfgCandidateId}
                onChange={(e) => onChangeCfgCandidateId(e.target.value)}
              >
                {agentConfig!.candidate_models.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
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
  onSwitchAgentMode?: (mode: AgentModeId) => void;
  onStartNewDraft: () => void;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession: (sessionId: string) => void;
  formatCompactScopes: (scopes: AgentScope[]) => string;
}

export const ChatSessionSidebar: React.FC<ChatSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  streamingSessionIds,
  onSwitchAgentMode,
  onStartNewDraft,
  onSelectSession,
  onDeleteSession,
  formatCompactScopes,
}) => {
  return (
    <aside
      className="chat-session-sidebar"
      data-testid="chat-session-sidebar"
      data-agent-sidebar="true"
      aria-label="会话列表"
    >
      {onSwitchAgentMode && (
        <AgentModeSwitcher
          activeMode="qa"
          onChangeMode={onSwitchAgentMode}
        />
      )}
      <button
        type="button"
        data-testid="btn-new-session"
        onClick={onStartNewDraft}
      >
        新建对话
      </button>

      <div className="chat-session-list" data-testid="chat-session-list">
        {sessions.length === 0 ? (
          <p className="meta-text">
            暂无历史会话，选择领域知识库并提问即可开始（跨领域历史会话全部保留在此）。
          </p>
        ) : (
          sessions.map((s) => {
            const selected = s.session_id === activeSessionId;
            const isRunning = Boolean(streamingSessionIds?.has(s.session_id));
            const sessionScopes = normalizeSessionScopes(s);
            return (
              <div
                key={s.session_id}
                className={`chat-session-item ${selected ? 'is-selected' : ''} ${isRunning ? 'is-running' : ''}`}
                data-testid={`chat-session-item-${s.session_id}`}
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
                <button
                  type="button"
                  className="btn-ghost"
                  data-testid={`btn-delete-session-${s.session_id}`}
                  aria-label={`删除会话 ${s.title}`}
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

export interface ChatWorkspaceHeaderProps {
  showSessionCol: boolean;
  sessionCount: number;
  showSettings: boolean;
  webSearchEnabled: boolean;
  toolbarScopeSummary: string;
  agentConfig: AgentConfigStatus | null;
  onSwitchAgentMode?: (mode: AgentModeId) => void;
  onBackToAgents?: () => void;
  onToggleSessionCol: () => void;
  onStartNewDraft: () => void;
  onToggleSettings: () => void;
}

export const ChatWorkspaceHeader: React.FC<ChatWorkspaceHeaderProps> = ({
  showSessionCol,
  sessionCount,
  showSettings,
  webSearchEnabled,
  toolbarScopeSummary,
  agentConfig,
  onSwitchAgentMode,
  onBackToAgents,
  onToggleSessionCol,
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
          className="agent-hub-toolbar-btn agent-hub-back-btn"
          data-testid="btn-back-to-agents"
          onClick={onBackToAgents}
        >
          ← 返回智能体
        </button>
      )}
      {!showSessionCol && onSwitchAgentMode && (
        <AgentModeSwitcher
          activeMode="qa"
          onChangeMode={onSwitchAgentMode}
          compact
        />
      )}
      {!showSessionCol && (
        <button
          type="button"
          className="qa-toolbar-new-btn"
          data-testid="btn-new-session"
          onClick={onStartNewDraft}
        >
          新建对话
        </button>
      )}
      <h2 className="qa-toolbar-title agent-hub-toolbar-title">知识问答</h2>
      <span className="tag agent-hub-tag-primary" data-testid="qa-toolbar-scope-summary">
        {toolbarScopeSummary}
      </span>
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
          {webSearchEnabled ? '馆藏优先 · 联网补充' : '只读馆藏 · 离线'}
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
    </div>

    <div className="agent-hub-toolbar-right">
      <button
        type="button"
        className={`qa-sessions-drawer-btn agent-hub-toolbar-btn ${showSessionCol ? 'is-open' : ''}`}
        data-testid="btn-toggle-session-col"
        aria-expanded={showSessionCol}
        onClick={onToggleSessionCol}
      >
        <span>{showSessionCol ? '收起会话栏' : '历史会话'}</span>
        <span className="qa-sessions-count-pill">{sessionCount}</span>
      </button>
      <button
        type="button"
        data-testid="btn-agent-settings"
        className={`agent-hub-toolbar-btn ${showSettings ? 'is-selected' : ''}`}
        onClick={onToggleSettings}
      >
        模型设置
      </button>
    </div>
  </div>
);
