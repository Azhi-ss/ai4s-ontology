import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient } from '../../api/client';
import {
  clearQaRun,
  getAgentRunSnapshot,
  getStreamingQaSessionIds,
  resolveQaRun,
  setQaRunWebSearch,
  setQaViewState,
  startQaRun,
  stopQaRun,
  useAgentRunSnapshot,
} from '../../state/agentRunManager';
import type {
  AgentChatMessage,
  AgentCitation,
  AgentScope,
  AgentSessionSummary,
  DomainInfo,
  LiteratureOpenRequest,
  OntologyBundle,
} from '../../types/ontology';
import {
  buildQaStarterPrompts,
  normalizeSessionScopes,
} from './ChatSettingsAndSidebar';
import { resolveDefaultCanvasTab } from './QaResearchCanvas';
import {
  parseAssistantRichBlocks,
  type ParsedAssistantRichAnswer,
  type ResearchCanvasTabId,
} from './qaRichBlocksParser';

const EMPTY_PARSED_RICH: ParsedAssistantRichAnswer = {
  proseBlocks: [],
  flowFigures: [],
  charts: [],
  tables: [],
};

export interface UseQaWorkspaceControllerArgs {
  domains: DomainInfo[];
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  initialPrompt?: string;
  onClearInitialPrompt?: () => void;
}

export function useQaWorkspaceController({
  domains,
  domainId,
  domainName,
  version,
  bundle,
  initialPrompt = '',
  onClearInitialPrompt,
}: UseQaWorkspaceControllerArgs) {
  const runSnap = useAgentRunSnapshot();
  const [showSessionCol, setShowSessionCol] = useState(() => runSnap.qaView.showSessionCol);
  const [sessions, setSessions] = useState<AgentSessionSummary[]>([]);
  const [activeRunKey, setActiveRunKey] = useState<string | null>(() =>
    initialPrompt ? null : runSnap.qaView.activeRunKey,
  );
  const [activeSessionId, setActiveSessionId] = useState<string | null>(() =>
    initialPrompt ? null : runSnap.qaView.activeSessionId,
  );
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const [selectedScopes, setSelectedScopes] = useState<AgentScope[]>(() =>
    domainId && version ? [{ domain_id: domainId, version }] : [],
  );
  const [scopeLocked, setScopeLocked] = useState<boolean>(false);
  const [webSearchEnabled, setWebSearchEnabled] = useState<boolean>(true);
  const [boundMessageId, setBoundMessageId] = useState<string | null>(null);
  const [manualTabByMsgId, setManualTabByMsgId] = useState<Record<string, ResearchCanvasTabId>>({});
  const [focusedFigureId, setFocusedFigureId] = useState<string | null>(null);
  const [highlightedRef, setHighlightedRef] = useState<number | null>(null);
  const [versionChoiceByDomain, setVersionChoiceByDomain] = useState<Record<string, string>>({});
  const [scopeSyncError, setScopeSyncError] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const skipAutoSelectRef = useRef<boolean>(Boolean(initialPrompt));
  const userTouchedDraftScopeRef = useRef<boolean>(false);

  const activeRun = useMemo(
    () => resolveQaRun(runSnap, activeRunKey ?? activeSessionId),
    [runSnap, activeRunKey, activeSessionId],
  );
  const streamingSessionIds = useMemo(
    () => getStreamingQaSessionIds(runSnap),
    [runSnap],
  );
  const streaming = Boolean(activeRun?.streaming);
  const displayMessages = activeRun ? activeRun.messages : messages;
  const displayScopes = activeRun ? activeRun.scopes : selectedScopes;
  const displayScopeLocked = activeRun ? activeRun.scopeLocked : scopeLocked;
  const displayWebSearchEnabled = activeRun ? activeRun.webSearchEnabled : webSearchEnabled;
  const effectiveSessionId = activeRun?.sessionId ?? activeSessionId;

  const domainMap = useMemo(() => {
    const map = new Map<string, DomainInfo>();
    for (const d of domains) map.set(d.id, d);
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

  useEffect(() => {
    if (
      activeSessionId === null &&
      !scopeLocked &&
      messages.length === 0 &&
      selectedScopes.length === 0 &&
      !userTouchedDraftScopeRef.current
    ) {
      const defaults = buildDefaultDraftScopes();
      if (defaults.length > 0) setSelectedScopes(defaults);
    }
  }, [activeSessionId, scopeLocked, messages.length, selectedScopes.length, buildDefaultDraftScopes]);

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
      if (scopesList.length === 0) return '未选知识库';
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

  const isLocked = displayScopeLocked || displayMessages.length > 0;
  const inConversation = displayMessages.length > 0 || streaming;
  const selectedDomainSet = useMemo(() => new Set(displayScopes.map((s) => s.domain_id)), [displayScopes]);
  const isAllSelected = domains.length > 0 && domains.every((d) => selectedDomainSet.has(d.id));
  const starterPrompts = useMemo(
    () => buildQaStarterPrompts({ selectedScopes: displayScopes, domains, domainId, fallbackDomainName: domainName }),
    [displayScopes, domains, domainId, domainName],
  );

  const applyLoadedSession = useCallback(
    (det: {
      session_id: string;
      domain_id: string;
      version: string;
      scopes?: AgentScope[];
      scope_locked?: boolean;
      web_search_enabled?: boolean;
      messages?: AgentChatMessage[];
    }) => {
      const loadedMsgs = det.messages ?? [];
      const loadedScopes = normalizeSessionScopes(det);
      const locked = Boolean(det.scope_locked || loadedMsgs.length > 0);
      setActiveRunKey(det.session_id);
      setActiveSessionId(det.session_id);
      setQaViewState({ activeRunKey: det.session_id, activeSessionId: det.session_id });
      setMessages(loadedMsgs);
      setSelectedScopes(loadedScopes);
      setScopeLocked(locked);
      setWebSearchEnabled(
        typeof det.web_search_enabled === 'boolean' ? det.web_search_enabled : true,
      );
      setBoundMessageId(null);
      setFocusedFigureId(null);
      setHighlightedRef(null);
      setScopeSyncError(null);
      userTouchedDraftScopeRef.current = true;
      setVersionChoiceByDomain((prev) => {
        const next = { ...prev };
        for (const sc of loadedScopes) {
          if (sc.version) next[sc.domain_id] = sc.version;
        }
        return next;
      });
    },
    [],
  );

  const loadSessions = useCallback(
    async (preferSessionId?: string | null) => {
      try {
        const res = await apiClient.listAgentSessions();
        const rows = res.sessions ?? [];
        setSessions(rows);
        const snap = getAgentRunSnapshot();
        const currentViewKey = snap.qaView.activeRunKey;
        const currentViewSid = snap.qaView.activeSessionId;
        const targetId = preferSessionId ?? currentViewSid;
        const runningTarget = targetId ? resolveQaRun(snap, targetId) : null;
        if (runningTarget?.streaming) {
          return;
        }
        if (targetId && rows.some((r) => r.session_id === targetId)) {
          const det = await apiClient.getAgentSession(targetId);
          applyLoadedSession(det.session);
        } else if (
          !preferSessionId &&
          rows.length > 0 &&
          !currentViewKey &&
          !currentViewSid &&
          !skipAutoSelectRef.current
        ) {
          const det = await apiClient.getAgentSession(rows[0].session_id);
          if (!skipAutoSelectRef.current) applyLoadedSession(det.session);
        }
      } catch {
        // Ignore session list failure
      }
    },
    [applyLoadedSession],
  );

  useEffect(() => {
    void loadSessions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (initialPrompt) {
      skipAutoSelectRef.current = true;
      userTouchedDraftScopeRef.current = false;
      setActiveRunKey(null);
      setActiveSessionId(null);
      setQaViewState({ activeRunKey: null, activeSessionId: null, showSessionCol: true });
      setMessages([]);
      setScopeLocked(false);
      setWebSearchEnabled(true);
      setBoundMessageId(null);
      setFocusedFigureId(null);
      setHighlightedRef(null);
      setScopeSyncError(null);
      setShowSessionCol(true);
      setSelectedScopes(buildDefaultDraftScopes());
      setInput(initialPrompt);
      onClearInitialPrompt?.();
    }
  }, [initialPrompt, onClearInitialPrompt, buildDefaultDraftScopes]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [displayMessages]);

  const parsedByMsgId = useMemo(() => {
    const map = new Map<string, ParsedAssistantRichAnswer>();
    for (const msg of displayMessages) {
      if (msg.role === 'assistant') {
        map.set(msg.id, parseAssistantRichBlocks(msg.content, msg.id));
      }
    }
    return map;
  }, [displayMessages]);

  const assistantTurns = useMemo(
    () => displayMessages.filter((m) => m.role === 'assistant'),
    [displayMessages],
  );
  const latestAssistantMsg =
    assistantTurns.length > 0 ? assistantTurns[assistantTurns.length - 1] : null;

  const activeAssistantMsg = useMemo<AgentChatMessage | null>(() => {
    if (boundMessageId) {
      const found = assistantTurns.find((m) => m.id === boundMessageId);
      if (found) return found;
    }
    return latestAssistantMsg;
  }, [assistantTurns, boundMessageId, latestAssistantMsg]);

  const activeParsedRich = useMemo<ParsedAssistantRichAnswer>(() => {
    if (!activeAssistantMsg) return EMPTY_PARSED_RICH;
    return parsedByMsgId.get(activeAssistantMsg.id) ?? EMPTY_PARSED_RICH;
  }, [activeAssistantMsg, parsedByMsgId]);

  const activeCitations = useMemo<AgentCitation[]>(
    () => activeAssistantMsg?.citations ?? [],
    [activeAssistantMsg],
  );

  const activeCanvasTab: ResearchCanvasTabId = useMemo(() => {
    if (!activeAssistantMsg) return 'citations';
    const override = manualTabByMsgId[activeAssistantMsg.id];
    if (override) return override;
    return resolveDefaultCanvasTab(activeParsedRich);
  }, [activeAssistantMsg, manualTabByMsgId, activeParsedRich]);

  const boundTurnLabel = useMemo<string | null>(() => {
    if (!activeAssistantMsg || !latestAssistantMsg) return null;
    if (activeAssistantMsg.id === latestAssistantMsg.id) return null;
    const idx = assistantTurns.findIndex((m) => m.id === activeAssistantMsg.id);
    return idx >= 0 ? `正在查看第 ${idx + 1}/${assistantTurns.length} 轮` : null;
  }, [activeAssistantMsg, latestAssistantMsg, assistantTurns]);

  const handleSelectCanvasTab = useCallback(
    (tab: ResearchCanvasTabId) => {
      if (!activeAssistantMsg) return;
      setManualTabByMsgId((prev) => ({ ...prev, [activeAssistantMsg.id]: tab }));
    },
    [activeAssistantMsg],
  );

  const handleSelectFigureAnchor = useCallback(
    (messageId: string, targetTab: ResearchCanvasTabId, figureId: string) => {
      setBoundMessageId(messageId);
      setFocusedFigureId(figureId);
      setManualTabByMsgId((prev) => ({ ...prev, [messageId]: targetTab }));
      window.setTimeout(() => {
        document
          .getElementById(`qa-canvas-figure-${figureId}`)
          ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 40);
    },
    [],
  );

  const handleBindTurnToCanvas = useCallback((messageId: string) => {
    setBoundMessageId(messageId);
    setFocusedFigureId(null);
    setHighlightedRef(null);
  }, []);

  const handleSelectSession = async (sessionId: string) => {
    setScopeSyncError(null);
    setBoundMessageId(null);
    setFocusedFigureId(null);
    skipAutoSelectRef.current = false;
    const snap = getAgentRunSnapshot();
    const existingRun = resolveQaRun(snap, sessionId);
    const nextRunKey = existingRun?.runKey ?? sessionId;
    setActiveRunKey(nextRunKey);
    setActiveSessionId(sessionId);
    setQaViewState({ activeRunKey: nextRunKey, activeSessionId: sessionId });
    if (existingRun) {
      setSelectedScopes(existingRun.scopes);
      setScopeLocked(existingRun.scopeLocked);
      setWebSearchEnabled(existingRun.webSearchEnabled);
      if (existingRun.streaming) {
        return;
      }
    }
    try {
      const det = await apiClient.getAgentSession(sessionId);
      const latestSnap = getAgentRunSnapshot();
      if (latestSnap.qaView.activeSessionId !== sessionId) return;
      applyLoadedSession(det.session);
      if ((det.session.messages ?? []).length > 0) {
        setShowSessionCol(false);
        setQaViewState({ showSessionCol: false });
      }
    } catch {
      // Ignore
    }
  };

  const handleStartNewDraft = () => {
    setScopeSyncError(null);
    skipAutoSelectRef.current = true;
    userTouchedDraftScopeRef.current = false;
    setActiveRunKey(null);
    setActiveSessionId(null);
    setQaViewState({ activeRunKey: null, activeSessionId: null, showSessionCol: true });
    setMessages([]);
    setScopeLocked(false);
    setWebSearchEnabled(true);
    setHighlightedRef(null);
    setBoundMessageId(null);
    setFocusedFigureId(null);
    setShowSessionCol(true);
    setSelectedScopes(buildDefaultDraftScopes());
    if (domainId && version) {
      setVersionChoiceByDomain((prev) => ({ ...prev, [domainId]: version }));
    }
  };

  const handleToggleWebSearch = () => {
    if (streaming) return;
    const nextVal = !displayWebSearchEnabled;
    setWebSearchEnabled(nextVal);
    const targetKey = activeRun?.runKey ?? effectiveSessionId;
    if (targetKey) {
      setQaRunWebSearch(targetKey, nextVal);
    }
    if (effectiveSessionId) {
      void apiClient
        .patchAgentSession(effectiveSessionId, { web_search_enabled: nextVal })
        .catch(() => undefined);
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
      setScopeSyncError(err instanceof Error ? err.message : '更新知识库范围失败');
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
        if (d.id === dom.id) ordered.push({ domain_id: d.id, version: chosenVer });
        else {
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
    if (streamingSessionIds.has(sessionId)) {
      stopQaRun(sessionId);
    }
    clearQaRun(sessionId);
    try {
      await apiClient.deleteAgentSession(sessionId);
      const next = sessions.filter((s) => s.session_id !== sessionId);
      setSessions(next);
      if (effectiveSessionId === sessionId) {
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
    if (!text || streaming || displayScopes.length === 0) return;
    if (!overrideQuestion) setInput('');
    setScopeSyncError(null);
    setHighlightedRef(null);
    setBoundMessageId(null);
    setFocusedFigureId(null);
    setShowSessionCol(false);
    setQaViewState({ showSessionCol: false });

    const sid = effectiveSessionId;
    const runKey =
      sid ?? `qa_draft_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const lockedScopesSnapshot = [...displayScopes];
    const webSearchSnapshot = displayWebSearchEnabled;
    setActiveRunKey(runKey);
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
      trace_steps: [],
      citations: [],
      metrics: null,
      web_search_enabled: webSearchSnapshot,
      streaming: true,
    };

    const nextMessages = [...displayMessages, userMsg, assistantMsg];
    const historyPayload = [
      ...displayMessages.map((m) => ({ role: m.role, content: m.content })),
      { role: 'user' as const, content: text },
    ];
    setMessages(nextMessages);

    await startQaRun({
      runKey,
      sessionId: sid,
      initialMessages: nextMessages,
      historyPayload,
      scopes: lockedScopesSnapshot,
      webSearchEnabled: webSearchSnapshot,
      assistantMsgId: asstId,
      title: text.slice(0, 28),
      onSessionsRefresh: async () => {
        try {
          const res = await apiClient.listAgentSessions();
          setSessions(res.sessions ?? []);
        } catch {
          // Ignore
        }
      },
    });
  };

  const handleOpenCitationLiterature = useCallback(
    (cite: AgentCitation, initialTab: 'text' | 'pdf') => {
      const targetDomain =
        cite.domain_id || displayScopes[0]?.domain_id || domainId;
      const targetSourceId = (cite.canonical_source_id || cite.source_id || '').trim();
      if (!targetDomain || !targetSourceId) return;
      setLitRequest({
        domainId: targetDomain,
        sourceId: targetSourceId,
        sessionId: effectiveSessionId,
        location: cite.location,
        quote: cite.quote,
        quoteKind: cite.quote_kind,
        pdfPage: cite.pdf_page ?? null,
        initialTab,
        fallbackTitle: cite.title ?? cite.source_title ?? cite.name,
        fallbackDoi: cite.doi ?? null,
      });
    },
    [displayScopes, domainId, effectiveSessionId],
  );

  const handleHighlightCitationRef = useCallback(
    (refNum: number, messageId?: string) => {
      const targetMsgId = messageId ?? activeAssistantMsg?.id ?? null;
      if (targetMsgId) {
        setBoundMessageId(targetMsgId);
        setManualTabByMsgId((prev) => ({ ...prev, [targetMsgId]: 'citations' }));
      }
      setHighlightedRef(refNum);
      window.setTimeout(() => {
        document
          .getElementById(`qa-citation-card-${refNum}`)
          ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 40);
    },
    [activeAssistantMsg],
  );

  const handleOpenInlineLiterature = useCallback(
    (req: { domainId?: string; sourceId: string; location?: string }) => {
      const targetDomain =
        req.domainId || displayScopes[0]?.domain_id || domainId;
      if (!targetDomain || !req.sourceId) return;
      const exactLocCite = req.location
        ? activeCitations.find(
            (c) =>
              (c.canonical_source_id === req.sourceId || c.source_id === req.sourceId) &&
              (!req.domainId || c.domain_id === req.domainId) &&
              c.location === req.location,
          )
        : undefined;
      const fallbackMetaCite = activeCitations.find(
        (c) =>
          (c.canonical_source_id === req.sourceId || c.source_id === req.sourceId) &&
          (!req.domainId || c.domain_id === req.domainId),
      );
      setLitRequest({
        domainId: targetDomain,
        sourceId: req.sourceId,
        sessionId: effectiveSessionId,
        location: req.location ?? exactLocCite?.location ?? fallbackMetaCite?.location,
        quote: req.location ? exactLocCite?.quote : fallbackMetaCite?.quote,
        quoteKind: req.location
          ? exactLocCite?.quote_kind
          : fallbackMetaCite?.quote_kind,
        pdfPage: req.location
          ? (exactLocCite?.pdf_page ?? null)
          : (fallbackMetaCite?.pdf_page ?? null),
        initialTab: 'text',
        fallbackTitle:
          fallbackMetaCite?.title ??
          fallbackMetaCite?.source_title ??
          fallbackMetaCite?.name ??
          null,
        fallbackDoi: fallbackMetaCite?.doi ?? null,
      });
    },
    [displayScopes, domainId, effectiveSessionId, activeCitations],
  );

  return {
    showSessionCol,
    setShowSessionCol: (next: boolean | ((prev: boolean) => boolean)) => {
      setShowSessionCol((prev) => {
        const resolved = typeof next === 'function' ? next(prev) : next;
        setQaViewState({ showSessionCol: resolved });
        return resolved;
      });
    },
    sessions,
    activeSessionId: effectiveSessionId,
    streamingSessionIds,
    messages: displayMessages,
    selectedScopes: displayScopes,
    versionChoiceByDomain,
    scopeSyncError,
    isLocked,
    inConversation,
    isAllSelected,
    webSearchEnabled: displayWebSearchEnabled,
    input,
    setInput,
    streaming,
    litRequest,
    setLitRequest,
    messagesEndRef,
    termNameByCode,
    starterPrompts,
    parsedByMsgId,
    activeAssistantMsg,
    activeParsedRich,
    activeCitations,
    activeCanvasTab,
    focusedFigureId,
    highlightedRef,
    boundTurnLabel,
    getDomainDisplayName,
    formatCompactScopes,
    handleSelectCanvasTab,
    handleSelectFigureAnchor,
    handleBindTurnToCanvas,
    handleResetToLatestTurn: () => {
      setBoundMessageId(null);
      setFocusedFigureId(null);
    },
    handleSelectSession,
    handleStartNewDraft,
    handleDeleteSession,
    handleToggleWebSearch,
    handleToggleScopeDomain,
    handleToggleAllScopes,
    handleChangeScopeVersion,
    handleSend,
    handleStop: () => {
      const targetKey = activeRun?.runKey ?? effectiveSessionId;
      if (targetKey) stopQaRun(targetKey);
    },
    handleOpenCitationLiterature,
    handleHighlightCitationRef,
    handleOpenInlineLiterature,
  };
}
