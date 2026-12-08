import React, { useEffect, useMemo, useRef, useState } from 'react';
import { apiClient, streamAgentChat } from '../api/client';
import type {
  AgentChatMessage,
  AgentCitation,
  AgentConfigStatus,
  AgentSessionSummary,
  OntologyBundle,
} from '../types/ontology';
import { MarkdownAnswer } from './MarkdownAnswer';

function isPlaceholderSource(
  sourceId?: string,
  doi?: string | null,
  sourceNote?: string,
): boolean {
  if (doi && doi.trim()) return false;
  const raw = `${sourceId ?? ''} ${sourceNote ?? ''}`.trim();
  if (!raw) return true;
  return (
    /^S0$/i.test((sourceId ?? '').trim()) ||
    /^S0$/i.test((sourceNote ?? '').trim()) ||
    /项目语义建模方法|公共语义骨架|共性骨架/.test(raw)
  );
}

interface ChatWorkspaceProps {
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  initialPrompt?: string;
  onClearInitialPrompt?: () => void;
  onLocateInAtlas: (code: string, targetDomainId?: string) => void;
  onDraftImported?: (draftId: string) => void;
}

export const ChatWorkspace: React.FC<ChatWorkspaceProps> = ({
  domainId,
  domainName,
  version,
  bundle,
  initialPrompt = '',
  onClearInitialPrompt,
  onLocateInAtlas,
  onDraftImported,
}) => {
  const [agentConfig, setAgentConfig] = useState<AgentConfigStatus | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [showSessionCol, setShowSessionCol] = useState(true);
  const [showEvidenceCol, setShowEvidenceCol] = useState(true);

  const [cfgMode, setCfgMode] = useState<string>('auto');
  const [cfgCandidateId, setCfgCandidateId] = useState<string>('');
  const [cfgBaseUrl, setCfgBaseUrl] = useState<string>('');
  const [cfgModel, setCfgModel] = useState<string>('');
  const [cfgApiKey, setCfgApiKey] = useState<string>('');
  const [cfgBusy, setCfgBusy] = useState(false);
  const [cfgMsg, setCfgMsg] = useState<string | null>(null);

  const [sessions, setSessions] = useState<AgentSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [importingFile, setImportingFile] = useState<string | null>(null);
  const [importNotice, setImportNotice] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const termNameByCode = useMemo(() => {
    const map = new Map<string, string>();
    if (!bundle) return map;
    for (const item of [
      ...bundle.entity_types,
      ...bundle.relation_types,
      ...bundle.properties,
      ...bundle.parameter_catalog,
    ]) {
      map.set(item.code, item.name);
    }
    return map;
  }, [bundle]);

  const starterPrompts = useMemo(() => {
    const entities = (bundle?.entity_types ?? []).filter(
      (e) => e.lifecycle_status !== 'deprecated',
    );
    const params = (bundle?.parameter_catalog ?? []).filter(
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
    prompts.push(`当前 ${domainName}（${version}）有哪些待补缺口与四环节成熟度状态？`);
    prompts.push(`对比当前工作台各材料领域在工艺过程与表征指标命名上的共性与差异`);
    prompts.push(`读取 ${domainName} 的 domain-rules.txt，总结关键抽取边界与单位约束`);
    return prompts.slice(0, 4);
  }, [bundle, domainName, version]);

  const loadConfig = async () => {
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
  };

  const loadSessions = async (preferSessionId?: string | null) => {
    try {
      const res = await apiClient.listAgentSessions();
      const rows = res.sessions ?? [];
      setSessions(rows);
      const targetId = preferSessionId ?? activeSessionId;
      if (targetId && rows.some((r) => r.session_id === targetId)) {
        const det = await apiClient.getAgentSession(targetId);
        setActiveSessionId(det.session.session_id);
        setMessages(det.session.messages ?? []);
      } else if (!preferSessionId && rows.length > 0 && !activeSessionId) {
        const det = await apiClient.getAgentSession(rows[0].session_id);
        setActiveSessionId(det.session.session_id);
        setMessages(det.session.messages ?? []);
      }
    } catch {
      // Ignore session list failure
    }
  };

  useEffect(() => {
    void loadConfig();
    void loadSessions();
  }, []);

  useEffect(() => {
    if (initialPrompt) {
      setInput(initialPrompt);
      onClearInitialPrompt?.();
    }
  }, [initialPrompt, onClearInitialPrompt]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages]);

  const activeCitations = useMemo<AgentCitation[]>(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const msg = messages[i];
      if (msg.role === 'assistant' && msg.citations && msg.citations.length > 0) {
        return msg.citations;
      }
    }
    return [];
  }, [messages]);

  const handleSelectSession = async (sessionId: string) => {
    if (streaming) return;
    setImportNotice(null);
    try {
      const det = await apiClient.getAgentSession(sessionId);
      setActiveSessionId(det.session.session_id);
      setMessages(det.session.messages ?? []);
    } catch {
      // Ignore
    }
  };

  const handleCreateSession = async () => {
    if (streaming) return;
    setImportNotice(null);
    try {
      const res = await apiClient.createAgentSession({
        domain_id: domainId,
        version,
        title: `${domainName} 新对话`,
      });
      setActiveSessionId(res.session.session_id);
      setMessages([]);
      await loadSessions(res.session.session_id);
    } catch {
      setActiveSessionId(null);
      setMessages([]);
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (streaming) return;
    try {
      await apiClient.deleteAgentSession(sessionId);
      const next = sessions.filter((s) => s.session_id !== sessionId);
      setSessions(next);
      if (activeSessionId === sessionId) {
        if (next.length > 0) {
          const det = await apiClient.getAgentSession(next[0].session_id);
          setActiveSessionId(det.session.session_id);
          setMessages(det.session.messages ?? []);
        } else {
          setActiveSessionId(null);
          setMessages([]);
        }
      }
    } catch {
      // Ignore
    }
  };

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

  const handleSend = async (overrideQuestion?: string) => {
    const text = (overrideQuestion ?? input).trim();
    if (!text || streaming) return;
    if (!overrideQuestion) setInput('');
    setImportNotice(null);

    let sid = activeSessionId;
    if (!sid) {
      try {
        const created = await apiClient.createAgentSession({
          domain_id: domainId,
          version,
          title: text.slice(0, 28),
        });
        sid = created.session.session_id;
        setActiveSessionId(sid);
      } catch {
        sid = undefined as unknown as string;
      }
    }

    const userMsg: AgentChatMessage = {
      id: `u_${Date.now()}`,
      role: 'user',
      content: text,
      tools: [],
      citations: [],
    };
    const asstId = `a_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const assistantMsg: AgentChatMessage = {
      id: asstId,
      role: 'assistant',
      content: '',
      tools: [],
      citations: [],
      draft_files: [],
      metrics: null,
      streaming: true,
    };

    const historyPayload = [
      ...messages.map((m) => ({ role: m.role, content: m.content })),
      { role: 'user' as const, content: text },
    ];

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamAgentChat(
        domainId,
        { messages: historyPayload, version, session_id: sid ?? undefined },
        {
          onMeta: (meta) => {
            if (typeof meta.session_id === 'string') {
              sid = meta.session_id;
              setActiveSessionId(meta.session_id);
            }
            const mName = typeof meta.model === 'string' ? meta.model : undefined;
            if (mName) {
              setMessages((prev) =>
                prev.map((m) => (m.id === asstId ? { ...m, model: mName } : m)),
              );
            }
          },
          onToolStart: (step) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === asstId ? { ...m, tools: [...(m.tools ?? []), step] } : m,
              ),
            );
          },
          onToolEnd: (step) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== asstId) return m;
                const existing = m.tools ?? [];
                const found = existing.some((t) => t.id === step.id);
                const nextTools = found
                  ? existing.map((t) =>
                      t.id === step.id
                        ? {
                            ...step,
                            description: step.description ?? t.description,
                            status: 'done' as const,
                          }
                        : t,
                    )
                  : [...existing, { ...step, status: 'done' as const }];
                return { ...m, tools: nextTools };
              }),
            );
          },
          onDelta: (deltaText) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === asstId ? { ...m, content: m.content + deltaText } : m,
              ),
            );
          },
          onCitations: (citations, draftFiles) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === asstId ? { ...m, citations, draft_files: draftFiles } : m,
              ),
            );
          },
          onMetrics: (metrics) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === asstId ? { ...m, metrics } : m)),
            );
          },
          onDone: (doneInfo) => {
            if (doneInfo.session_id) sid = doneInfo.session_id;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === asstId
                  ? {
                      ...m,
                      streaming: false,
                      mode: doneInfo.mode,
                      refused: doneInfo.refused,
                      model: doneInfo.model ?? m.model,
                    }
                  : m,
              ),
            );
          },
        },
        controller.signal,
      );
      await loadSessions(sid);
    } catch (err) {
      if ((err as { name?: string })?.name !== 'AbortError') {
        const errMsg = err instanceof Error ? err.message : '对话请求中断';
        setMessages((prev) =>
          prev.map((m) =>
            m.id === asstId ? { ...m, streaming: false, error: errMsg } : m,
          ),
        );
      } else {
        setMessages((prev) =>
          prev.map((m) => (m.id === asstId ? { ...m, streaming: false } : m)),
        );
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  };

  const handleImportDraft = async (filename: string) => {
    if (!activeSessionId) return;
    setImportingFile(filename);
    setImportNotice(null);
    try {
      const res = await apiClient.importSessionDraft(activeSessionId, {
        domain_id: domainId,
        filename,
      });
      setImportNotice(`已将 ${filename} 导入审阅草稿 ${res.draft.draft_id}`);
      onDraftImported?.(res.draft.draft_id);
    } catch (err) {
      setImportNotice(err instanceof Error ? err.message : '草稿导入失败');
    } finally {
      setImportingFile(null);
    }
  };

  const gridClassName = [
    'chat-workspace-grid',
    showSessionCol ? '' : 'no-sessions',
    showEvidenceCol ? '' : 'no-evidence',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <section
      className="page-surface"
      data-testid="qa-drawer"
      aria-label="智能问答工作区"
    >
      {/* UI-SPEC §6.2: Single-line neutral status bar */}
      <div className="surface-toolbar">
        <div className="row-wrap">
          <h2 style={{ fontSize: '16px', fontWeight: 700 }}>智能问答</h2>
          <span className="tag">
            {domainName} · {version}
          </span>
          <span className="tag" data-testid="agent-model-status">
            {agentConfig?.online ? `模型：${agentConfig.model}` : '离线沙箱引擎'}
          </span>
          <span className="tag" data-testid="agent-sandbox-status">
            {agentConfig?.sandbox?.available
              ? `沙箱已启用 (${agentConfig.sandbox.backend})`
              : `沙箱：${agentConfig?.sandbox?.label ?? '检测中…'}`}
          </span>
        </div>

        <div className="row-wrap">
          <button
            type="button"
            data-testid="btn-toggle-session-col"
            onClick={() => setShowSessionCol((prev) => !prev)}
          >
            {showSessionCol ? '收起会话栏' : '展开会话栏'}
          </button>
          <button
            type="button"
            data-testid="btn-toggle-evidence-col"
            onClick={() => setShowEvidenceCol((prev) => !prev)}
          >
            {showEvidenceCol ? '收起引用栏' : '展开引用栏'}
          </button>
          <button
            type="button"
            data-testid="btn-agent-settings"
            className={showSettings ? 'is-selected' : ''}
            onClick={() => setShowSettings((prev) => !prev)}
          >
            模型设置
          </button>
        </div>
      </div>

      {showSettings && (
        <form
          className="surface-pane pane-divider-top form-grid"
          data-testid="agent-settings-panel"
          onSubmit={handleSaveConfig}
        >
          <div className="row-wrap">
            <div className="field-group" style={{ flex: '1 1 200px' }}>
              <label className="field-label" htmlFor="agent-mode-select">
                推理模式（沙箱始终强制开启）
              </label>
              <select
                id="agent-mode-select"
                value={cfgMode}
                onChange={(e) => setCfgMode(e.target.value)}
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
                    onChange={(e) => setCfgCandidateId(e.target.value)}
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
                  onChange={(e) => setCfgBaseUrl(e.target.value)}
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
                  onChange={(e) => setCfgModel(e.target.value)}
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
                  onChange={(e) => setCfgApiKey(e.target.value)}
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
            <button type="button" onClick={() => setShowSettings(false)}>
              收起
            </button>
          </div>
        </form>
      )}

      {importNotice && (
        <div className="surface-toolbar banner-success">
          <span>{importNotice}</span>
          <button type="button" onClick={() => setImportNotice(null)}>
            关闭
          </button>
        </div>
      )}

      {/* 3-Column Continuous Workspace */}
      <div className={gridClassName}>
        {/* Left: Collapsible Sessions Sidebar */}
        {showSessionCol && (
          <aside
            className="chat-session-sidebar"
            data-testid="chat-session-sidebar"
            aria-label="会话列表"
          >
            <button
              type="button"
              data-testid="btn-new-session"
              onClick={() => void handleCreateSession()}
              disabled={streaming}
            >
              新建对话
            </button>

            <div className="chat-session-list" data-testid="chat-session-list">
              {sessions.length === 0 ? (
                <p className="meta-text">
                  暂无历史会话，提问或点击「新建对话」开始（支持自管理 transcript.json 与 notes.md）。
                </p>
              ) : (
                sessions.map((s) => {
                  const selected = s.session_id === activeSessionId;
                  return (
                    <div
                      key={s.session_id}
                      className={`chat-session-item ${selected ? 'is-selected' : ''}`}
                      data-testid={`chat-session-item-${s.session_id}`}
                    >
                      <button
                        type="button"
                        className="chat-session-select-btn"
                        onClick={() => void handleSelectSession(s.session_id)}
                      >
                        <span
                          className="wrap-anywhere"
                          style={{ fontWeight: selected ? 600 : 400 }}
                        >
                          {s.title || s.session_id}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="btn-ghost"
                        data-testid={`btn-delete-session-${s.session_id}`}
                        aria-label={`删除会话 ${s.title}`}
                        onClick={() => void handleDeleteSession(s.session_id)}
                        style={{ minHeight: '28px', padding: '2px 8px' }}
                      >
                        ×
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </aside>
        )}

        {/* Center: Streaming Conversation */}
        <div
          className="chat-main-stream"
          data-testid="chat-main-stream"
          aria-label="对话流"
        >
          <div className="chat-messages-scroll" data-testid="agent-message-list">
            {messages.length === 0 ? (
              <div className="stack-md">
                <div className="subtle-region stack-sm">
                  <strong>沙箱受控问答</strong>
                  <p className="meta-text prose-measure">
                    模型仅通过受控 <code>bash</code> 工具在只读数据仓（
                    <code>$ONTOLOGY_DATA_DIR</code>）中自主检索、追踪路径并核对原文依据，无网络与密钥访问权限。
                  </p>
                </div>
                <div className="chat-starter-grid">
                  {starterPrompts.map((promptText, idx) => (
                    <button
                      key={idx}
                      type="button"
                      className="agent-starter-btn"
                      data-testid="agent-starter-prompt"
                      onClick={() => void handleSend(promptText)}
                    >
                      {promptText}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg) =>
                msg.role === 'user' ? (
                  <div
                    key={msg.id}
                    className="agent-bubble-user"
                    data-testid="agent-msg-user"
                  >
                    {msg.content}
                  </div>
                ) : (
                  <div
                    key={msg.id}
                    className="agent-bubble-assistant"
                    data-testid="agent-msg-assistant"
                  >
                    {(msg.tools ?? []).length > 0 && (() => {
                      const toolsList = msg.tools ?? [];
                      const latestDesc = [...toolsList]
                        .reverse()
                        .find((t) => Boolean(t.description))?.description;
                      return (
                        <details
                          className="agent-tool-trace"
                          data-testid="agent-tool-trace"
                        >
                          <summary>
                            <span className="wrap-anywhere">
                              {latestDesc
                                ? `工具调用轨迹（已执行 ${toolsList.length} 次沙箱 bash 查询）：${latestDesc}`
                                : `工具调用轨迹：已执行 ${toolsList.length} 次沙箱 bash 查询`}
                            </span>
                            {toolsList.some((t) => t.status === 'running') && (
                              <span className="tag">执行中</span>
                            )}
                          </summary>
                          <div
                            className="agent-tool-trace-list"
                            data-testid="agent-tool-trace-details"
                          >
                            {toolsList.map((t) => (
                              <div key={t.id} className="agent-tool-step">
                                <div
                                  className="row-wrap"
                                  style={{ justifyContent: 'space-between' }}
                                >
                                  <div className="stack-sm" style={{ minWidth: 0, flex: '1 1 240px' }}>
                                    {t.description ? (
                                      <>
                                        <strong className="wrap-anywhere">
                                          {t.description}
                                        </strong>
                                        <code className="meta-text wrap-anywhere">
                                          $ {t.command}
                                        </code>
                                      </>
                                    ) : (
                                      <code className="wrap-anywhere" style={{ fontWeight: 600 }}>
                                        $ {t.command}
                                      </code>
                                    )}
                                  </div>
                                  <div className="row-wrap">
                                    <span
                                      className={`tag ${
                                        t.status === 'running'
                                          ? ''
                                          : t.exit_code === 0
                                            ? 'tag-success'
                                            : 'tag-error'
                                      }`}
                                    >
                                      {t.status === 'running'
                                        ? '运行中'
                                        : `exit ${t.exit_code ?? 0}`}
                                    </span>
                                    {t.duration_ms !== undefined && (
                                      <span className="meta-text">{t.duration_ms}ms</span>
                                    )}
                                  </div>
                                </div>
                                {t.output && (
                                  <pre className="bash-output-pre">{t.output}</pre>
                                )}
                              </div>
                            ))}
                          </div>
                        </details>
                      );
                    })()}

                    {msg.refused && (
                      <div>
                        <span className="tag tag-warning">严格有据拒答</span>
                      </div>
                    )}

                    <div className="agent-answer-body" data-testid="agent-answer-body">
                      {msg.content ? (
                        <MarkdownAnswer
                          content={msg.content}
                          citations={msg.citations ?? []}
                          termNameByCode={termNameByCode}
                          onLocateInAtlas={onLocateInAtlas}
                        />
                      ) : msg.streaming ? (
                        <span className="meta-text">
                          正在沙箱内检索本体数据仓并推演有据结论…
                        </span>
                      ) : null}
                    </div>

                    {msg.draft_files && msg.draft_files.length > 0 && (
                      <div className="row-wrap">
                        {msg.draft_files.map((fname) => (
                          <button
                            key={fname}
                            type="button"
                            data-testid="btn-import-session-draft"
                            disabled={importingFile === fname}
                            onClick={() => void handleImportDraft(fname)}
                          >
                            {importingFile === fname
                              ? `正在导入 ${fname}…`
                              : `将 ${fname} 导入为草稿`}
                          </button>
                        ))}
                      </div>
                    )}

                    {msg.error && (
                      <div className="banner banner-error">
                        <span>{msg.error}</span>
                      </div>
                    )}

                    {msg.metrics && (
                      <div className="agent-metrics-bar" data-testid="agent-turn-metrics">
                        <span>
                          tokens {msg.metrics.tokens_in} / {msg.metrics.tokens_out}
                        </span>
                        <span>·</span>
                        <span>上下文占用 {msg.metrics.context_used_pct}%</span>
                        <span>·</span>
                        <span>耗时 {msg.metrics.elapsed_sec}s</span>
                        <span>·</span>
                        <span>bash {msg.metrics.bash_calls} 次</span>
                        {msg.metrics.estimated_cost_usd !== null &&
                          msg.metrics.estimated_cost_usd !== undefined && (
                            <>
                              <span>·</span>
                              <span>估算 ${msg.metrics.estimated_cost_usd.toFixed(4)}</span>
                            </>
                          )}
                      </div>
                    )}
                  </div>
                ),
              )
            )}
            <div ref={messagesEndRef} />
          </div>

          <form
            className="chat-composer-form"
            onSubmit={(e) => {
              e.preventDefault();
              void handleSend();
            }}
          >
            <textarea
              data-testid="agent-chat-input"
              rows={3}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder="输入任意本体查询问题（Enter 发送，Shift+Enter 换行）…"
            />
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <span className="meta-text">
                会话记录保存至 transcript.json · 支持在图谱中定位引用概念
              </span>
              <div className="row-wrap">
                {streaming && (
                  <button
                    type="button"
                    className="btn-danger"
                    data-testid="btn-agent-stop"
                    onClick={() => abortRef.current?.abort()}
                  >
                    停止生成
                  </button>
                )}
                <button
                  type="submit"
                  className="btn-primary"
                  data-testid="btn-agent-send"
                  disabled={streaming || !input.trim()}
                >
                  {streaming ? '推演中…' : '发送提问'}
                </button>
              </div>
            </div>
          </form>
        </div>

        {/* Right: Collapsible Citation Anchor Sidebar */}
        {showEvidenceCol && (
          <aside
            className="chat-evidence-sidebar"
            data-testid="chat-evidence-sidebar"
            aria-label="本轮引用概念与原文依据"
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <strong>本轮引用 ({activeCitations.length})</strong>
            </div>

            <div className="chat-evidence-scroll" data-testid="agent-citations">
              {activeCitations.length === 0 ? (
                <p className="meta-text">
                  回答中引用的本体概念、版本、原文引句与 DOI 将展示在此，支持点击定位回图谱。
                </p>
              ) : (
                activeCitations.map((cite, idx) => {
                  const hidePlaceholder = isPlaceholderSource(
                    cite.source_id,
                    cite.doi,
                    cite.source_note,
                  );
                  const showQuote =
                    Boolean(cite.quote) &&
                    !(hidePlaceholder && /公共语义骨架|共性骨架/.test(cite.quote || ''));
                  return (
                    <div
                      key={`${cite.domain_id}-${cite.code}-${idx}`}
                      className="evidence-anchor-item"
                    >
                      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                        <strong>{cite.name}</strong>
                        <span className="tag">
                          {cite.domain_id} · {cite.version}
                        </span>
                      </div>
                      <span className="meta-text code-id">{cite.code}</span>
                      {cite.definition && (
                        <p className="meta-text prose-measure">{cite.definition}</p>
                      )}
                      {showQuote && (
                        <blockquote className="evidence-quote wrap-anywhere">
                          “{cite.quote}”
                        </blockquote>
                      )}
                      {!hidePlaceholder && (cite.doi || cite.source_id || cite.source_note) && (
                        <span className="meta-text wrap-anywhere">
                          来源：
                          {cite.doi
                            ? `${cite.source_id} · ${cite.doi}`
                            : cite.source_id || cite.source_note}
                        </span>
                      )}
                      <div>
                        <button
                          type="button"
                          data-testid={`btn-locate-in-atlas-${cite.code}`}
                          onClick={() => onLocateInAtlas(cite.code, cite.domain_id)}
                        >
                          在图谱中定位
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </aside>
        )}
      </div>
    </section>
  );
};
