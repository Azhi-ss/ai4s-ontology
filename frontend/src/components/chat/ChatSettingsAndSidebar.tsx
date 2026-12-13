import React, { useCallback, useEffect, useState } from 'react';
import { apiClient } from '../../api/client';
import type {
  AgentConfigStatus,
  AgentModeId,
  AgentScope,
  AgentSessionSummary,
  OntologyBundle,
} from '../../types/ontology';
import { AgentModeSwitcher } from '../AgentModeSwitcher';

export function buildQaStarterPrompts(opts: {
  selectedScopes: AgentScope[];
  bundle: OntologyBundle | null;
  domainId: string;
  version: string;
  getDomainDisplayName: (domainId: string) => string;
}): string[] {
  const { selectedScopes, bundle, domainId, version, getDomainDisplayName } = opts;
  if (selectedScopes.length > 1) {
    const names = selectedScopes.map((s) => getDomainDisplayName(s.domain_id));
    return [
      `对比 ${names.join(' 与 ')} 在工艺过程与表征指标命名上的共性与差异`,
      `分别列出已选图谱（${names.join('、')}）的核心实体层级与主要关系约束`,
      `总结已选图谱各自的待补缺口与四环节成熟度现状`,
    ];
  }
  const primaryScope = selectedScopes[0];
  const primaryDid = primaryScope?.domain_id ?? domainId;
  const primaryVer = primaryScope?.version ?? version;
  const primaryName = getDomainDisplayName(primaryDid);
  const matchingBundle = bundle && bundle.domain_id === primaryDid ? bundle : null;

  const entities = (matchingBundle?.entity_types ?? []).filter(
    (e) => e.lifecycle_status !== 'deprecated',
  );
  const params = (matchingBundle?.parameter_catalog ?? []).filter(
    (p) => p.lifecycle_status !== 'deprecated',
  );
  const leafEnt = entities.length > 2 ? entities[entities.length - 1] : entities[0];
  const firstParam = params[0];
  const prompts: string[] = [];
  if (leafEnt && firstParam) {
    prompts.push(
      `${leafEnt.name}到${firstParam.name}有哪些允许关系路径？引用了哪些论文或标准依据？`,
    );
  }
  if (primaryName) {
    prompts.push(`当前 ${primaryName}（${primaryVer}）有哪些待补缺口与四环节成熟度状态？`);
    prompts.push(`读取 ${primaryName} 的 domain-rules.txt，总结关键抽取边界与单位约束`);
  }
  return prompts.slice(0, 4);
}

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
      setCfgMode(cfg.mode || 'auto');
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
      if (cfgMode === 'pi_candidate' && cfgCandidateId) {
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
}): AgentScope[] {
  if (Array.isArray(session.scopes) && session.scopes.length > 0) {
    const out: AgentScope[] = [];
    const seen = new Set<string>();
    for (const s of session.scopes) {
      const did = (s.domain_id || '').trim();
      const ver = (s.version || '').trim();
      if (!did) continue;
      const key = `${did}@${ver}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ domain_id: did, version: ver });
    }
    if (out.length > 0) return out;
  }
  if (session.domain_id) {
    return [{ domain_id: session.domain_id, version: session.version ?? '' }];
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
      <div className="row-wrap">
        <div className="field-group" style={{ flex: '1 1 200px' }}>
          <label className="field-label" htmlFor="agent-mode-select">
            推理模式（沙箱始终强制开启）
          </label>
          <select
            id="agent-mode-select"
            value={cfgMode}
            onChange={(e) => onChangeCfgMode(e.target.value)}
          >
            <option value="auto">自动探测本机 OpenAI 配置</option>
            <option value="pi_candidate">选择本机已配置候选模型</option>
            <option value="custom">自定义 OpenAI 兼容接口</option>
            <option value="offline">仅使用沙箱离线工具回退</option>
          </select>
        </div>

        {cfgMode === 'pi_candidate' &&
          (agentConfig?.candidate_models?.length ?? 0) > 0 && (
            <div className="field-group" style={{ flex: '2 1 260px' }}>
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
  streaming: boolean;
  onSwitchAgentMode?: (mode: AgentModeId) => void;
  onStartNewDraft: () => void;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession: (sessionId: string) => void;
  formatCompactScopes: (scopes: AgentScope[]) => string;
}

export const ChatSessionSidebar: React.FC<ChatSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  streaming,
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
      aria-label="会话列表"
    >
      {onSwitchAgentMode && (
        <AgentModeSwitcher
          activeMode="qa"
          onChangeMode={onSwitchAgentMode}
          disabled={streaming}
        />
      )}
      <button
        type="button"
        data-testid="btn-new-session"
        onClick={onStartNewDraft}
        disabled={streaming}
      >
        新建对话
      </button>

      <div className="chat-session-list" data-testid="chat-session-list">
        {sessions.length === 0 ? (
          <p className="meta-text">
            暂无历史会话，选择本体图谱并提问即可开始（跨图谱历史会话全部保留在此）。
          </p>
        ) : (
          sessions.map((s) => {
            const selected = s.session_id === activeSessionId;
            const sessionScopes = normalizeSessionScopes(s);
            return (
              <div
                key={s.session_id}
                className={`chat-session-item ${selected ? 'is-selected' : ''}`}
                data-testid={`chat-session-item-${s.session_id}`}
              >
                <button
                  type="button"
                  className="chat-session-select-btn"
                  onClick={() => onSelectSession(s.session_id)}
                >
                  <div className="chat-session-btn-body">
                    <span
                      className="wrap-anywhere"
                      style={{ fontWeight: selected ? 600 : 400 }}
                    >
                      {s.title || s.session_id}
                    </span>
                    <span
                      className="chat-session-scope-badge wrap-anywhere"
                      data-testid={`chat-session-scope-${s.session_id}`}
                    >
                      {formatCompactScopes(sessionScopes)}
                    </span>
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
