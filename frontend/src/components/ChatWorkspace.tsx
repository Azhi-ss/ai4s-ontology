import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient, streamAgentChat } from '../api/client';
import type {
  AgentChatMessage,
  AgentCitation,
  AgentModeId,
  AgentScope,
  AgentSessionSummary,
  DomainInfo,
  LiteratureOpenRequest,
  OntologyBundle,
} from '../types/ontology';
import { AgentModeSwitcher } from './AgentModeSwitcher';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { ChatEvidenceSidebar } from './chat/ChatEvidenceSidebar';
import { ChatMessageStream } from './chat/ChatMessageStream';
import {
  ChatModelSettingsForm,
  ChatSessionSidebar,
  normalizeSessionScopes,
  useAgentConfigState,
} from './chat/ChatSettingsAndSidebar';

interface ChatWorkspaceProps {
  domains: DomainInfo[];
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  initialPrompt?: string;
  onClearInitialPrompt?: () => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onDraftImported?: (draftId: string) => void;
  onSwitchAgentMode?: (mode: AgentModeId) => void;
  onBridgeToBuilder?: (opts: {
    domainId: string;
    baselineVersion: string;
    prefillPrompt: string;
  }) => void;
}

export const ChatWorkspace: React.FC<ChatWorkspaceProps> = ({
  domains,
  domainId,
  domainName,
  version,
  bundle,
  initialPrompt = '',
  onClearInitialPrompt,
  onLocateInAtlas,
  onDraftImported,
  onSwitchAgentMode,
  onBridgeToBuilder,
}) => {
  const {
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
  } = useAgentConfigState();
  const [showSessionCol, setShowSessionCol] = useState(true);
  const [showEvidenceCol, setShowEvidenceCol] = useState(true);

  const [sessions, setSessions] = useState<AgentSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const [selectedScopes, setSelectedScopes] = useState<AgentScope[]>(() =>
    domainId && version ? [{ domain_id: domainId, version }] : [],
  );
  const [scopeLocked, setScopeLocked] = useState<boolean>(false);
  const [versionChoiceByDomain, setVersionChoiceByDomain] = useState<Record<string, string>>({});
  const [scopeSyncError, setScopeSyncError] = useState<string | null>(null);

  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [importingFile, setImportingFile] = useState<string | null>(null);
  const [importNotice, setImportNotice] = useState<string | null>(null);
  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const skipAutoSelectRef = useRef<boolean>(Boolean(initialPrompt));
  const userTouchedDraftScopeRef = useRef<boolean>(false);

  const domainMap = useMemo(() => {
    const map = new Map<string, DomainInfo>();
    for (const d of domains) {
      map.set(d.id, d);
    }
    return map;
  }, [domains]);

  const buildDefaultDraftScopes = useCallback((): AgentScope[] => {
    if (domainId) {
      const dom = domainMap.get(domainId);
      const ver = version || dom?.head_version || '';
      if (ver) return [{ domain_id: domainId, version: ver }];
    }
    if (domains.length > 0) {
      return [{ domain_id: domains[0].id, version: domains[0].head_version }];
    }
    return [];
  }, [domainId, version, domainMap, domains]);

  // Keep per-domain version choices seeded from published domains
  useEffect(() => {
    if (domains.length === 0) return;
    setVersionChoiceByDomain((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const d of domains) {
        const current = next[d.id];
        if (!current || (d.release_versions.length > 0 && !d.release_versions.includes(current))) {
          next[d.id] =
            d.id === domainId && version && d.release_versions.includes(version)
              ? version
              : d.head_version;
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [domains, domainId, version]);

  // Seed default draft scope once domains arrive (only if still in untouched empty draft)
  useEffect(() => {
    if (
      activeSessionId === null &&
      !scopeLocked &&
      messages.length === 0 &&
      selectedScopes.length === 0 &&
      !userTouchedDraftScopeRef.current
    ) {
      const defaults = buildDefaultDraftScopes();
      if (defaults.length > 0) {
        setSelectedScopes(defaults);
      }
    }
  }, [
    activeSessionId,
    scopeLocked,
    messages.length,
    selectedScopes.length,
    buildDefaultDraftScopes,
  ]);

  const getDomainDisplayName = useCallback(
    (did: string): string => {
      const found = domainMap.get(did);
      if (found?.display_name) return found.display_name;
      if (did === domainId && domainName) return domainName;
      return did;
    },
    [domainMap, domainId, domainName],
  );

  const formatCompactScopes = useCallback(
    (scopesList: AgentScope[]): string => {
      if (scopesList.length === 0) return '未选图谱';
      const names = scopesList.map((s) => getDomainDisplayName(s.domain_id));
      if (names.length === 1) return names[0];
      if (names.length <= 2) return `${names[0]} + ${names[1]}`;
      return `${names[0]} + ${names[1]} 等${names.length}个`;
    },
    [getDomainDisplayName],
  );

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

  const isLocked = scopeLocked || messages.length > 0;
  const selectedDomainSet = useMemo(
    () => new Set(selectedScopes.map((s) => s.domain_id)),
    [selectedScopes],
  );
  const isAllSelected =
    domains.length > 0 && domains.every((d) => selectedDomainSet.has(d.id));

  const starterPrompts = useMemo(() => {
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
  }, [selectedScopes, bundle, domainId, version, getDomainDisplayName]);

  const applyLoadedSession = useCallback((det: {
    session_id: string;
    domain_id: string;
    version: string;
    scopes?: AgentScope[];
    scope_locked?: boolean;
    messages?: AgentChatMessage[];
  }) => {
    const loadedMsgs = det.messages ?? [];
    const loadedScopes = normalizeSessionScopes(det);
    const locked = Boolean(det.scope_locked || loadedMsgs.length > 0);
    setActiveSessionId(det.session_id);
    setMessages(loadedMsgs);
    setSelectedScopes(loadedScopes);
    setScopeLocked(locked);
    setScopeSyncError(null);
    userTouchedDraftScopeRef.current = true;
    setVersionChoiceByDomain((prev) => {
      const next = { ...prev };
      for (const sc of loadedScopes) {
        if (sc.version) next[sc.domain_id] = sc.version;
      }
      return next;
    });
  }, []);

  const loadSessions = useCallback(
    async (preferSessionId?: string | null) => {
      try {
        // Always load ALL sessions across all graphs (no domain_id filter)
        const res = await apiClient.listAgentSessions();
        const rows = res.sessions ?? [];
        setSessions(rows);
        const targetId = preferSessionId ?? activeSessionId;
        if (targetId && rows.some((r) => r.session_id === targetId)) {
          const det = await apiClient.getAgentSession(targetId);
          applyLoadedSession(det.session);
        } else if (
          !preferSessionId &&
          rows.length > 0 &&
          !activeSessionId &&
          !skipAutoSelectRef.current
        ) {
          const det = await apiClient.getAgentSession(rows[0].session_id);
          applyLoadedSession(det.session);
        }
      } catch {
        // Ignore session list failure
      }
    },
    [activeSessionId, applyLoadedSession],
  );

  useEffect(() => {
    void loadSessions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (initialPrompt) {
      skipAutoSelectRef.current = true;
      userTouchedDraftScopeRef.current = false;
      setActiveSessionId(null);
      setMessages([]);
      setScopeLocked(false);
      setScopeSyncError(null);
      setSelectedScopes(buildDefaultDraftScopes());
      setInput(initialPrompt);
      onClearInitialPrompt?.();
    }
  }, [initialPrompt, onClearInitialPrompt, buildDefaultDraftScopes]);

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
    setScopeSyncError(null);
    skipAutoSelectRef.current = false;
    try {
      const det = await apiClient.getAgentSession(sessionId);
      applyLoadedSession(det.session);
    } catch {
      // Ignore
    }
  };

  // Clean unlocked draft state — repeated clicks never create duplicate empty sessions
  const handleStartNewDraft = () => {
    if (streaming) return;
    setImportNotice(null);
    setScopeSyncError(null);
    skipAutoSelectRef.current = true;
    userTouchedDraftScopeRef.current = false;
    setActiveSessionId(null);
    setMessages([]);
    setScopeLocked(false);
    const defaults = buildDefaultDraftScopes();
    setSelectedScopes(defaults);
    if (domainId && version) {
      setVersionChoiceByDomain((prev) => ({ ...prev, [domainId]: version }));
    }
  };

  const syncUnlockedSessionScopes = async (nextScopes: AgentScope[]) => {
    if (!activeSessionId || isLocked || nextScopes.length === 0) return;
    try {
      const updated = await apiClient.patchAgentSession(activeSessionId, {
        scopes: nextScopes,
      });
      setScopeSyncError(null);
      setSessions((prev) =>
        prev.map((s) =>
          s.session_id === activeSessionId
            ? {
                ...s,
                title: updated.session.title,
                domain_id: updated.session.domain_id,
                version: updated.session.version,
                scopes: updated.session.scopes,
                scope_locked: updated.session.scope_locked,
                updated_at: updated.session.updated_at,
              }
            : s,
        ),
      );
    } catch (err) {
      setScopeSyncError(err instanceof Error ? err.message : '更新会话图谱范围失败');
    }
  };

  const handleToggleScopeDomain = (dom: DomainInfo) => {
    if (isLocked || streaming) return;
    userTouchedDraftScopeRef.current = true;
    setScopeSyncError(null);
    const exists = selectedScopes.some((s) => s.domain_id === dom.id);
    let nextScopes: AgentScope[];
    if (exists) {
      nextScopes = selectedScopes.filter((s) => s.domain_id !== dom.id);
    } else {
      const chosenVer = versionChoiceByDomain[dom.id] || dom.head_version;
      const ordered: AgentScope[] = [];
      for (const d of domains) {
        if (d.id === dom.id) {
          ordered.push({ domain_id: d.id, version: chosenVer });
        } else {
          const prevSc = selectedScopes.find((s) => s.domain_id === d.id);
          if (prevSc) ordered.push(prevSc);
        }
      }
      nextScopes = ordered;
    }
    setSelectedScopes(nextScopes);
    void syncUnlockedSessionScopes(nextScopes);
  };

  const handleToggleAllScopes = () => {
    if (isLocked || streaming) return;
    userTouchedDraftScopeRef.current = true;
    setScopeSyncError(null);
    const nextScopes: AgentScope[] = isAllSelected
      ? []
      : domains.map((d) => ({
          domain_id: d.id,
          version: versionChoiceByDomain[d.id] || d.head_version,
        }));
    setSelectedScopes(nextScopes);
    void syncUnlockedSessionScopes(nextScopes);
  };

  const handleChangeScopeVersion = (dom: DomainInfo, nextVer: string) => {
    if (isLocked || streaming) return;
    userTouchedDraftScopeRef.current = true;
    setScopeSyncError(null);
    setVersionChoiceByDomain((prev) => ({ ...prev, [dom.id]: nextVer }));
    if (selectedScopes.some((s) => s.domain_id === dom.id)) {
      const nextScopes = selectedScopes.map((s) =>
        s.domain_id === dom.id ? { ...s, version: nextVer } : s,
      );
      setSelectedScopes(nextScopes);
      void syncUnlockedSessionScopes(nextScopes);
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
          applyLoadedSession(det.session);
        } else {
          handleStartNewDraft();
        }
      }
    } catch {
      // Ignore
    }
  };

  const handleSend = async (overrideQuestion?: string) => {
    const text = (overrideQuestion ?? input).trim();
    if (!text || streaming || selectedScopes.length === 0) return;
    if (!overrideQuestion) setInput('');
    setImportNotice(null);
    setScopeSyncError(null);

    let sid = activeSessionId;
    const lockedScopesSnapshot = [...selectedScopes];

    // Lock immediately on first user question submission
    setScopeLocked(true);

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
        {
          messages: historyPayload,
          scopes: lockedScopesSnapshot,
          session_id: sid ?? undefined,
        },
        {
          onMeta: (meta) => {
            if (typeof meta.session_id === 'string') {
              sid = meta.session_id;
              setActiveSessionId(meta.session_id);
            }
            if (Array.isArray(meta.scopes) && meta.scopes.length > 0) {
              setSelectedScopes(meta.scopes as AgentScope[]);
            }
            if (meta.scope_locked === true) {
              setScopeLocked(true);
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
            if (doneInfo.scopes && doneInfo.scopes.length > 0) {
              setSelectedScopes(doneInfo.scopes);
            }
            setScopeLocked(true);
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

  const handleOpenCitationLiterature = useCallback(
    (cite: AgentCitation, initialTab: 'text' | 'pdf') => {
      const targetDomain =
        cite.domain_id || selectedScopes[0]?.domain_id || domainId;
      const targetSourceId = (cite.canonical_source_id || cite.source_id || '').trim();
      if (!targetDomain || !targetSourceId) return;
      setLitRequest({
        domainId: targetDomain,
        sourceId: targetSourceId,
        sessionId: activeSessionId,
        location: cite.location,
        quote: cite.quote,
        quoteKind: cite.quote_kind,
        pdfPage: cite.pdf_page ?? null,
        initialTab,
        fallbackTitle: cite.source_title ?? cite.name,
        fallbackDoi: cite.doi ?? null,
      });
    },
    [selectedScopes, domainId, activeSessionId],
  );

  const handleOpenInlineLiterature = useCallback(
    (req: { domainId?: string; sourceId: string; location?: string }) => {
      const targetDomain =
        req.domainId || selectedScopes[0]?.domain_id || domainId;
      if (!targetDomain || !req.sourceId) return;
      const matchedCite = activeCitations.find(
        (c) =>
          (c.canonical_source_id === req.sourceId || c.source_id === req.sourceId) &&
          (!req.domainId || c.domain_id === req.domainId),
      );
      setLitRequest({
        domainId: targetDomain,
        sourceId: req.sourceId,
        sessionId: activeSessionId,
        location: req.location ?? matchedCite?.location,
        quote: matchedCite?.quote,
        quoteKind: matchedCite?.quote_kind,
        pdfPage: matchedCite?.pdf_page ?? null,
        initialTab: 'text',
        fallbackTitle: matchedCite?.source_title ?? matchedCite?.name ?? null,
        fallbackDoi: matchedCite?.doi ?? null,
      });
    },
    [selectedScopes, domainId, activeSessionId, activeCitations],
  );

  const handleImportDraft = async (filename: string) => {
    if (!activeSessionId) return;
    setImportingFile(filename);
    setImportNotice(null);
    const targetDomainId = selectedScopes[0]?.domain_id || domainId;
    try {
      const res = await apiClient.importSessionDraft(activeSessionId, {
        domain_id: targetDomainId,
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

  const toolbarScopeSummary =
    selectedScopes.length === 1
      ? `${getDomainDisplayName(selectedScopes[0].domain_id)} · ${selectedScopes[0].version}`
      : selectedScopes.length > 1
        ? `已选 ${selectedScopes.length} 个图谱`
        : '未选图谱';

  return (
    <section
      className="page-surface"
      data-testid="qa-drawer"
      aria-label="智能问答工作区"
    >
      {/* UI-SPEC §6.2: Single-line neutral status bar */}
      <div className="surface-toolbar">
        <div className="row-wrap">
          {!showSessionCol && onSwitchAgentMode && (
            <AgentModeSwitcher
              activeMode="qa"
              onChangeMode={onSwitchAgentMode}
              compact
              disabled={streaming}
            />
          )}
          <h2 style={{ fontSize: '16px', fontWeight: 700 }}>知识问答</h2>
          <span className="tag">只读 · 断网</span>
          <span className="tag" data-testid="qa-toolbar-scope-summary">
            {toolbarScopeSummary}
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
        <ChatModelSettingsForm
          agentConfig={agentConfig}
          cfgMode={cfgMode}
          cfgCandidateId={cfgCandidateId}
          cfgBaseUrl={cfgBaseUrl}
          cfgModel={cfgModel}
          cfgApiKey={cfgApiKey}
          cfgBusy={cfgBusy}
          cfgMsg={cfgMsg}
          onChangeCfgMode={setCfgMode}
          onChangeCfgCandidateId={setCfgCandidateId}
          onChangeCfgBaseUrl={setCfgBaseUrl}
          onChangeCfgModel={setCfgModel}
          onChangeCfgApiKey={setCfgApiKey}
          onSaveConfig={handleSaveConfig}
          onClose={() => setShowSettings(false)}
        />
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
        {showSessionCol && (
          <ChatSessionSidebar
            sessions={sessions}
            activeSessionId={activeSessionId}
            streaming={streaming}
            onSwitchAgentMode={onSwitchAgentMode}
            onStartNewDraft={handleStartNewDraft}
            onSelectSession={(sid) => void handleSelectSession(sid)}
            onDeleteSession={(sid) => void handleDeleteSession(sid)}
            formatCompactScopes={formatCompactScopes}
          />
        )}

        <ChatMessageStream
          domains={domains}
          domainId={domainId}
          version={version}
          messages={messages}
          selectedScopes={selectedScopes}
          versionChoiceByDomain={versionChoiceByDomain}
          isLocked={isLocked}
          isAllSelected={isAllSelected}
          scopeSyncError={scopeSyncError}
          starterPrompts={starterPrompts}
          streaming={streaming}
          importingFile={importingFile}
          input={input}
          termNameByCode={termNameByCode}
          messagesEndRef={messagesEndRef}
          getDomainDisplayName={getDomainDisplayName}
          onStartNewDraft={handleStartNewDraft}
          onToggleAllScopes={handleToggleAllScopes}
          onToggleScopeDomain={handleToggleScopeDomain}
          onChangeScopeVersion={handleChangeScopeVersion}
          onChangeInput={setInput}
          onSend={(overrideQ) => void handleSend(overrideQ)}
          onStop={() => abortRef.current?.abort()}
          onImportDraft={(fname) => void handleImportDraft(fname)}
          onLocateInAtlas={onLocateInAtlas}
          onOpenInlineLiterature={handleOpenInlineLiterature}
          onBridgeToBuilder={onBridgeToBuilder}
        />

        {showEvidenceCol && (
          <ChatEvidenceSidebar
            activeCitations={activeCitations}
            selectedScopes={selectedScopes}
            domainId={domainId}
            getDomainDisplayName={getDomainDisplayName}
            onOpenCitationLiterature={handleOpenCitationLiterature}
            onLocateInAtlas={onLocateInAtlas}
          />
        )}
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={
          litRequest ? getDomainDisplayName(litRequest.domainId) : undefined
        }
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
