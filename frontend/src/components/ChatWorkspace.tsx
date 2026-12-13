import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient, streamAgentChat } from '../api/client';
import type {
  AgentChatMessage,
  AgentCitation,
  AgentConfigStatus,
  AgentModeId,
  AgentScope,
  AgentSessionSummary,
  DomainInfo,
  LiteratureOpenRequest,
  OntologyBundle,
} from '../types/ontology';
import { AgentModeSwitcher } from './AgentModeSwitcher';
import {
  LiteratureReaderDrawer,
  resolvePdfUnavailableMessage,
} from './LiteratureReaderDrawer';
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

function normalizeSessionScopes(session: {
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
    void loadConfig();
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
        {/* Left: Collapsible Cross-Graph Sessions Sidebar */}
        {showSessionCol && (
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
              onClick={handleStartNewDraft}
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
                        onClick={() => void handleSelectSession(s.session_id)}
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
                        onClick={() => void handleDeleteSession(s.session_id)}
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
        )}

        {/* Center: Streaming Conversation + Explicit Scope Selector / Locked Bar */}
        <div
          className="chat-main-stream"
          data-testid="chat-main-stream"
          aria-label="对话流"
        >
          {/* Read-only Locked Scope Bar once session has started */}
          {isLocked && (
            <div
              className="qa-scope-locked-bar"
              data-testid="qa-scope-locked-bar"
              role="region"
              aria-label="已锁定图谱范围"
            >
              <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
                <span className="field-label">已锁定图谱：</span>
                {selectedScopes.map((sc) => (
                  <span
                    key={`${sc.domain_id}@${sc.version}`}
                    className="tag tag-selected"
                  >
                    {getDomainDisplayName(sc.domain_id)} · {sc.version}
                  </span>
                ))}
              </div>
              <button
                type="button"
                data-testid="btn-new-chat-switch-scope"
                onClick={handleStartNewDraft}
                disabled={streaming}
              >
                新建对话切换图谱
              </button>
            </div>
          )}

          <div className="chat-messages-scroll" data-testid="agent-message-list">
            {messages.length === 0 ? (
              <div className="stack-md">
                {/* Explicit Graph Scope Selector (visible before first message) */}
                {!isLocked && (
                  <div
                    className="subtle-region qa-scope-selector"
                    data-testid="qa-scope-selector"
                    role="region"
                    aria-label="本体图谱范围选择器"
                  >
                    <div className="qa-scope-header">
                      <strong className="wrap-anywhere">
                        选择本次对话回答所依据的本体图谱（发送首问后锁定）
                      </strong>
                      <button
                        type="button"
                        data-testid="qa-scope-select-all"
                        className={isAllSelected ? 'is-selected' : ''}
                        aria-pressed={isAllSelected}
                        disabled={streaming || domains.length === 0}
                        onClick={handleToggleAllScopes}
                      >
                        全部已发布图谱
                      </button>
                    </div>

                    <div className="qa-scope-options">
                      {domains.map((dom) => {
                        const activeSc = selectedScopes.find((s) => s.domain_id === dom.id);
                        const checked = Boolean(activeSc);
                        const versions =
                          dom.release_versions.length > 0
                            ? dom.release_versions
                            : [dom.head_version];
                        const chosenVersion =
                          activeSc?.version ||
                          versionChoiceByDomain[dom.id] ||
                          dom.head_version;
                        return (
                          <div
                            key={dom.id}
                            className={`qa-scope-option-row ${checked ? 'is-selected' : ''}`}
                          >
                            <button
                              type="button"
                              className={`qa-scope-pill ${checked ? 'is-selected' : ''}`}
                              data-testid={`qa-scope-option-${dom.id}`}
                              aria-pressed={checked}
                              disabled={streaming}
                              onClick={() => handleToggleScopeDomain(dom)}
                            >
                              <span className="qa-scope-check" aria-hidden="true">
                                {checked ? '✓' : ''}
                              </span>
                              <span className="wrap-anywhere">{dom.display_name}</span>
                            </button>
                            <select
                              className="qa-scope-version-select"
                              data-testid={`qa-scope-version-${dom.id}`}
                              aria-label={`${dom.display_name} 版本`}
                              value={chosenVersion}
                              disabled={streaming}
                              onChange={(e) =>
                                handleChangeScopeVersion(dom, e.target.value)
                              }
                            >
                              {versions.map((ver) => (
                                <option key={ver} value={ver}>
                                  {ver}
                                </option>
                              ))}
                            </select>
                          </div>
                        );
                      })}
                    </div>

                    {selectedScopes.length === 0 && (
                      <p
                        className="qa-scope-empty-hint"
                        data-testid="qa-scope-empty-hint"
                        role="status"
                      >
                        请至少选择一个本体图谱
                      </p>
                    )}

                    {scopeSyncError && (
                      <p className="meta-text" role="alert">
                        {scopeSyncError}
                      </p>
                    )}
                  </div>
                )}

                <div className="subtle-region stack-sm">
                  <strong>沙箱受控问答</strong>
                  <p className="meta-text prose-measure">
                    模型优先通过显式 <code>ontology_graph</code> 图谱工具在进程内检索已锁定本体图谱并核对原文依据，同时保留受控沙箱{' '}
                    <code>bash</code>（<code>$ONTOLOGY_DATA_DIR</code> 只读）用于上下文整理与草稿产出，未选图谱由系统沙箱隔离，无网络与密钥访问权限。
                  </p>
                </div>

                <div className="chat-starter-grid">
                  {starterPrompts.map((promptText, idx) => (
                    <button
                      key={idx}
                      type="button"
                      className="agent-starter-btn"
                      data-testid="agent-starter-prompt"
                      disabled={streaming || selectedScopes.length === 0}
                      onClick={() => void handleSend(promptText)}
                    >
                      {promptText}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg, msgIdx) =>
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
                      const graphCount = toolsList.filter(
                        (t) => t.tool === 'ontology_graph',
                      ).length;
                      const bashCount = toolsList.length - graphCount;
                      const countLabel =
                        graphCount > 0 && bashCount > 0
                          ? `图谱工具 ${graphCount} 次 · 沙箱 bash ${bashCount} 次`
                          : graphCount > 0
                            ? `已执行 ${graphCount} 次图谱工具查询`
                            : `已执行 ${toolsList.length} 次沙箱 bash 查询`;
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
                                ? `工具调用轨迹（${countLabel}）：${latestDesc}`
                                : `工具调用轨迹：${countLabel}`}
                            </span>
                            {toolsList.some((t) => t.status === 'running') && (
                              <span className="tag">执行中</span>
                            )}
                          </summary>
                          <div
                            className="agent-tool-trace-list"
                            data-testid="agent-tool-trace-details"
                          >
                            {toolsList.map((t) => {
                              const isGraphTool = t.tool === 'ontology_graph';
                              const cmdDisplay = isGraphTool
                                ? t.command
                                : `$ ${t.command}`;
                              return (
                                <div key={t.id} className="agent-tool-step">
                                  <div
                                    className="row-wrap"
                                    style={{ justifyContent: 'space-between' }}
                                  >
                                    <div
                                      className="stack-sm"
                                      style={{ minWidth: 0, flex: '1 1 240px' }}
                                    >
                                      {t.description ? (
                                        <>
                                          <strong className="wrap-anywhere">
                                            {t.description}
                                          </strong>
                                          <code className="meta-text wrap-anywhere">
                                            {cmdDisplay}
                                          </code>
                                        </>
                                      ) : (
                                        <code
                                          className="wrap-anywhere"
                                          style={{ fontWeight: 600 }}
                                        >
                                          {cmdDisplay}
                                        </code>
                                      )}
                                    </div>
                                    <div className="row-wrap">
                                      {isGraphTool && (
                                        <span className="tag">图谱工具</span>
                                      )}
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
                              );
                            })}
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
                          onOpenLiterature={handleOpenInlineLiterature}
                        />
                      ) : msg.streaming ? (
                        <span className="meta-text">
                          正在沙箱内检索已选本体图谱并推演有据结论…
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

                    <div className="agent-answer-footer">
                      {msg.metrics ? (
                        <div className="agent-metrics-bar" data-testid="agent-turn-metrics">
                          <span>
                            tokens {msg.metrics.tokens_in} / {msg.metrics.tokens_out}
                          </span>
                          <span>·</span>
                          <span>上下文占用 {msg.metrics.context_used_pct}%</span>
                          <span>·</span>
                          <span>耗时 {msg.metrics.elapsed_sec}s</span>
                          {(msg.metrics.graph_calls ?? 0) > 0 && (
                            <>
                              <span>·</span>
                              <span>图谱 {msg.metrics.graph_calls} 次</span>
                            </>
                          )}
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
                      ) : (
                        <span />
                      )}

                      {!msg.streaming && msg.content && onBridgeToBuilder && (
                        <button
                          type="button"
                          className="btn-ghost btn-compact"
                          data-testid="btn-bridge-to-builder"
                          onClick={() => {
                            const primary = selectedScopes[0];
                            const targetDid = primary?.domain_id || domainId;
                            const targetVer = primary?.version || version;
                            let prevUserQuestion = '';
                            for (let k = msgIdx - 1; k >= 0; k -= 1) {
                              if (messages[k]?.role === 'user') {
                                prevUserQuestion = messages[k].content;
                                break;
                              }
                            }
                            const excerpt = msg.content.replace(/\s+/g, ' ').slice(0, 140);
                            const prefill = prevUserQuestion
                              ? `针对知识问答发现的本体缺口进行增量补全：原问题「${prevUserQuestion.slice(0, 80)}」（问答摘要：${excerpt}…），请检索开放获取文献并补充缺失的通用概念与关系约束。`
                              : `补充该领域当前缺失的通用本体概念与文献证据（参考问答上下文：${excerpt}…）`;
                            onBridgeToBuilder({
                              domainId: targetDid,
                              baselineVersion: targetVer,
                              prefillPrompt: prefill,
                            });
                          }}
                        >
                          去建本体智能体补全此缺口
                        </button>
                      )}
                    </div>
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
                {selectedScopes.length === 0
                  ? '请至少选择一个本体图谱后再发送提问'
                  : '会话记录保存至 transcript.json · 支持在图谱中定位引用概念'}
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
                  disabled={streaming || !input.trim() || selectedScopes.length === 0}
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
                  回答中引用的本体概念、所属图谱与版本、原文引句与 DOI 将展示在此，支持点击跨图谱定位回图谱。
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
                  const isSummaryQuote =
                    cite.quote_kind === 'source_summary' || cite.source_id === 'S0';
                  const citeDomainLabel = cite.domain_id
                    ? getDomainDisplayName(cite.domain_id)
                    : '';
                  const isLiteratureCard =
                    cite.citation_type === 'literature' || !cite.code;
                  const effectiveSourceId = (
                    cite.canonical_source_id ||
                    cite.source_id ||
                    ''
                  ).trim();
                  const canInspectSource =
                    !hidePlaceholder &&
                    Boolean(effectiveSourceId) &&
                    Boolean(cite.domain_id || selectedScopes[0]?.domain_id || domainId);
                  const pdfExplicitlyUnavailable = cite.has_pdf === false;
                  const pdfUnavailableHint = pdfExplicitlyUnavailable
                    ? resolvePdfUnavailableMessage({
                        reason: cite.pdf_unavailable_reason,
                        sourceFormat: cite.source_format,
                      })
                    : null;
                  return (
                    <div
                      key={`${cite.domain_id}-${cite.version}-${cite.code || effectiveSourceId}-${cite.location || ''}-${idx}`}
                      className="evidence-anchor-item"
                      data-testid={
                        showQuote
                          ? isSummaryQuote
                            ? 'qa-citation-item-summary'
                            : 'qa-citation-item-verbatim'
                          : 'qa-citation-item'
                      }
                    >
                      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                        <strong className="wrap-anywhere">{cite.name}</strong>
                        <div className="row-wrap">
                          {isLiteratureCard && (
                            <span className="tag" data-testid="qa-badge-literature-item">
                              文献原文
                            </span>
                          )}
                          {showQuote && (
                            <span
                              className={`tag ${isSummaryQuote ? 'tag-warning' : ''}`}
                              data-testid={
                                isSummaryQuote
                                  ? 'qa-badge-source-summary'
                                  : 'qa-badge-verbatim-quote'
                              }
                            >
                              {isSummaryQuote ? '来源摘要' : '原文引句'}
                            </span>
                          )}
                          <span className="tag">
                            {citeDomainLabel || cite.domain_id} · {cite.version}
                          </span>
                        </div>
                      </div>
                      {cite.code ? (
                        isLiteratureCard && cite.concept_name ? (
                          <span className="meta-text wrap-anywhere">
                            关联概念：{cite.concept_name} (
                            <span className="code-id">{cite.code}</span>)
                          </span>
                        ) : (
                          <span className="meta-text code-id wrap-anywhere">{cite.code}</span>
                        )
                      ) : effectiveSourceId ? (
                        <span className="meta-text wrap-anywhere">{effectiveSourceId}</span>
                      ) : null}
                      {cite.definition && (
                        <p className="meta-text prose-measure">{cite.definition}</p>
                      )}
                      {cite.location && !hidePlaceholder && (
                        <span
                          className="meta-text wrap-anywhere"
                          data-testid="qa-citation-location"
                        >
                          位置：{cite.location}
                        </span>
                      )}
                      {showQuote &&
                        (isSummaryQuote ? (
                          <div
                            className="evidence-summary wrap-anywhere"
                            data-testid="qa-citation-summary-text"
                          >
                            {cite.quote}
                          </div>
                        ) : (
                          <blockquote
                            className="evidence-quote wrap-anywhere"
                            data-testid="qa-citation-verbatim-quote"
                          >
                            “{cite.quote}”
                          </blockquote>
                        ))}
                      {!hidePlaceholder &&
                        (cite.doi || cite.source_id || cite.source_note) && (
                          <span className="meta-text wrap-anywhere">
                            来源：
                            {cite.source_title && cite.source_id
                              ? `${cite.source_id} · ${cite.source_title}`
                              : cite.doi && cite.source_id
                                ? `${cite.source_id} · ${cite.doi}`
                                : cite.source_id || cite.source_note}
                            {cite.source_title && cite.doi ? ` (${cite.doi})` : ''}
                          </span>
                        )}
                      {pdfUnavailableHint && canInspectSource && (
                        <span
                          className="meta-text wrap-anywhere"
                          data-testid="qa-citation-pdf-unavailable-hint"
                        >
                          {pdfUnavailableHint}
                        </span>
                      )}
                      <div className="row-wrap">
                        {canInspectSource && (
                          <>
                            <button
                              type="button"
                              data-testid={`btn-view-paper-text-${cite.source_id}`}
                              data-citation-action="view-text"
                              onClick={() => handleOpenCitationLiterature(cite, 'text')}
                            >
                              查看原文段落
                            </button>
                            <button
                              type="button"
                              data-testid={`btn-view-paper-pdf-${cite.source_id}`}
                              data-citation-action="view-pdf"
                              disabled={pdfExplicitlyUnavailable}
                              title={pdfUnavailableHint ?? '内嵌预览原版 PDF'}
                              onClick={() => handleOpenCitationLiterature(cite, 'pdf')}
                            >
                              预览原版 PDF
                            </button>
                          </>
                        )}
                        {cite.code && (
                          <button
                            type="button"
                            data-testid={`btn-locate-in-atlas-${cite.code}`}
                            onClick={() =>
                              onLocateInAtlas(cite.code, cite.domain_id, cite.version)
                            }
                          >
                            在图谱中定位
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </aside>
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
