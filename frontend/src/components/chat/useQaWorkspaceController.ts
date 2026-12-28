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
  AgentScope,
  AgentSessionSummary,
  AtlasModuleId,
  DomainInfo,
  OntologyBundle,
  PanoramaCoverageResponse,
  QaPrefillRequest,
} from '../../types/ontology';
import {
  clearSessionLocalKeys,
  loadLastSessionId,
  saveLastSessionId,
} from '../../state/sessionStorageScope';
import { useQaAttachments } from './useQaAttachments';
import {
  buildQaStarterPrompts,
  normalizeSessionScopes,
} from './ChatSettingsAndSidebar';
import {
  buildPrefilledScopes,
  createQaTurnMessages,
  findMatchingQaSession,
  formatCompactScopeLabels,
} from './qaScopeHelpers';
import { useQaCanvasAndLit } from './useQaCanvasAndLit';

export interface UseQaWorkspaceControllerArgs {
  domains: DomainInfo[];
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  initialPrompt?: string;
  onClearInitialPrompt?: () => void;
  qaPrefill?: QaPrefillRequest | null;
  onConsumeQaPrefill?: () => void;
  selectedModelId?: string | null;
}

export function useQaWorkspaceController({
  domains,
  domainId,
  domainName,
  version,
  bundle,
  initialPrompt = '',
  onClearInitialPrompt,
  qaPrefill,
  onConsumeQaPrefill,
  selectedModelId,
}: UseQaWorkspaceControllerArgs) {
  const runSnap = useAgentRunSnapshot();
  const [showSessionCol, setShowSessionCol] = useState(() => runSnap.qaView.showSessionCol);
  const [showCanvas, setShowCanvas] = useState(false);
  const [sessions, setSessions] = useState<AgentSessionSummary[]>([]);
  const [panoramaCoverage, setPanoramaCoverage] = useState<PanoramaCoverageResponse | null>(null);
  const [activeRunKey, setActiveRunKey] = useState<string | null>(() =>
    initialPrompt || qaPrefill ? null : runSnap.qaView.activeRunKey,
  );
  const [activeSessionId, setActiveSessionId] = useState<string | null>(() =>
    initialPrompt || qaPrefill ? null : runSnap.qaView.activeSessionId,
  );
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const [selectedScopes, setSelectedScopes] = useState<AgentScope[]>(() =>
    domainId && version ? [{ domain_id: domainId, version }] : [],
  );
  const [scopeLocked, setScopeLocked] = useState<boolean>(false);
  const [webSearchEnabled, setWebSearchEnabled] = useState<boolean>(true);
  const [versionChoiceByDomain, setVersionChoiceByDomain] = useState<Record<string, string>>({});
  const [scopeSyncError, setScopeSyncError] = useState<string | null>(null);
  const [input, setInput] = useState('');

  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const skipAutoSelectRef = useRef<boolean>(Boolean(initialPrompt || qaPrefill));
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
  const qaAttach = useQaAttachments(effectiveSessionId);
  const canvasLit = useQaCanvasAndLit({
    displayMessages,
    displayScopes,
    domainId,
    effectiveSessionId,
    setShowCanvas,
  });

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
    (scopesList: AgentScope[]): string =>
      formatCompactScopeLabels(scopesList, getDomainDisplayName),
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
  const selectedModuleId: AtlasModuleId | '' = '';
  const inConversation = displayMessages.length > 0 || streaming;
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
      saveLastSessionId('qa', det.session_id);
      setMessages(loadedMsgs);
      setSelectedScopes(loadedScopes);
      setScopeLocked(locked);
      setWebSearchEnabled(
        typeof det.web_search_enabled === 'boolean' ? det.web_search_enabled : true,
      );
      canvasLit.resetCanvasFocus();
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
        const targetId = preferSessionId ?? currentViewSid ?? loadLastSessionId('qa');
        const runningTarget = targetId ? resolveQaRun(snap, targetId) : null;
        if (runningTarget?.streaming) {
          return;
        }
        if (targetId && rows.some((r) => r.session_id === targetId)) {
          const det = await apiClient.getAgentSession(targetId);
          const latestSid = getAgentRunSnapshot().qaView.activeSessionId;
          if (!latestSid || latestSid === targetId) {
            applyLoadedSession(det.session);
          }
        } else if (
          !preferSessionId &&
          rows.length > 0 &&
          !currentViewKey &&
          !currentViewSid &&
          !skipAutoSelectRef.current
        ) {
          const det = await apiClient.getAgentSession(rows[0].session_id);
          if (!skipAutoSelectRef.current && !getAgentRunSnapshot().qaView.activeSessionId) {
            applyLoadedSession(det.session);
          }
        }
      } catch {
        // Ignore session list failure
      }
    },
    [applyLoadedSession],
  );

  useEffect(() => {
    void loadSessions();
    apiClient.getPanoramaCoverage().then(setPanoramaCoverage).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (initialPrompt) {
      skipAutoSelectRef.current = true;
      userTouchedDraftScopeRef.current = false;
      setActiveRunKey(null);
      setActiveSessionId(null);
      setQaViewState({ activeRunKey: null, activeSessionId: null });
      setMessages([]);
      setScopeLocked(false);
      setWebSearchEnabled(true);
      canvasLit.resetCanvasFocus();
      setScopeSyncError(null);
      setSelectedScopes(buildDefaultDraftScopes());
      setInput(initialPrompt);
      onClearInitialPrompt?.();
    }
  }, [initialPrompt, onClearInitialPrompt, buildDefaultDraftScopes, canvasLit.resetCanvasFocus]);

  useEffect(() => {
    if (!qaPrefill || domains.length === 0) return;
    skipAutoSelectRef.current = true;
    const req = qaPrefill;
    onConsumeQaPrefill?.();
    const applyFresh = () => {
      userTouchedDraftScopeRef.current = true;
      setActiveRunKey(null);
      setActiveSessionId(null);
      setQaViewState({ activeRunKey: null, activeSessionId: null });
      setMessages([]);
      setScopeLocked(false);
      setSelectedScopes(buildPrefilledScopes(req.domain_id, '', domains, version));
      canvasLit.resetCanvasFocus();
      setScopeSyncError(null);
      if (req.question) setInput(req.question);
    };
    if (!req.prefer_existing_session) {
      applyFresh();
      return;
    }
    void (async () => {
      let list = sessions;
      if (list.length === 0) {
        try {
          const res = await apiClient.listAgentSessions();
          list = res.sessions ?? [];
          setSessions(list);
        } catch {
          list = [];
        }
      }
      const match = findMatchingQaSession(list, req.domain_id);
      if (match) {
        await handleSelectSession(match.session_id);
        if (req.question) setInput(req.question);
      } else {
        applyFresh();
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qaPrefill, domains]);

  useEffect(() => {
    if (displayMessages.length > 0) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [displayMessages]);

  const handleSelectSession = async (sessionId: string) => {
    setScopeSyncError(null);
    canvasLit.resetCanvasFocus();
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
    setQaViewState({ activeRunKey: null, activeSessionId: null });
    saveLastSessionId('qa', null);
    qaAttach.resetDraftAttachments(true);
    setMessages([]);
    setScopeLocked(false);
    setWebSearchEnabled(true);
    canvasLit.resetCanvasFocus();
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
    const chosenVer = versionChoiceByDomain[dom.id] || dom.head_version;
    const nextScopes: AgentScope[] = [{ domain_id: dom.id, version: chosenVer }];
    setSelectedScopes(nextScopes);
    void syncUnlockedSessionScopes(nextScopes);
  };

  const handleSelectModule = (_nextMod: AtlasModuleId | '') => {
    // OW-34: Same-material QA is unified across all M1–M8 partitions (no single-module locking).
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

  const handlePinSession = async (sessionId: string, nextPinned: boolean) => {
    try {
      await apiClient.patchAgentSession(sessionId, { pinned: nextPinned });
      setSessions((await apiClient.listAgentSessions()).sessions ?? []);
    } catch { /* Ignore */ }
  };
  const handleRenameSession = async (sessionId: string, nextTitle: string) => {
    const clean = nextTitle.trim();
    if (!clean) return;
    try {
      const updated = await apiClient.patchAgentSession(sessionId, { title: clean });
      setSessions((prev) => prev.map((s) => (s.session_id === sessionId ? { ...s, title: updated.session.title } : s)));
    } catch { /* Ignore */ }
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (streamingSessionIds.has(sessionId)) stopQaRun(sessionId);
    clearQaRun(sessionId);
    clearSessionLocalKeys('qa', sessionId);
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
    } catch { /* Ignore */ }
  };

  const handleSend = async (overrideQuestion?: string) => {
    const text = (overrideQuestion ?? input).trim();
    if (!text || streaming || displayScopes.length === 0) return;
    if (!overrideQuestion) setInput('');
    setScopeSyncError(null);
    canvasLit.resetCanvasFocus();

    const sid = effectiveSessionId;
    const runKey =
      sid ?? `qa_draft_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const lockedScopesSnapshot = [...displayScopes];
    const webSearchSnapshot = displayWebSearchEnabled;
    setActiveRunKey(runKey);
    setScopeLocked(true);

    const { userMsg, assistantMsg, assistantId: asstId } = createQaTurnMessages(
      text,
      webSearchSnapshot,
    );

    const nextMessages = [...displayMessages, userMsg, assistantMsg];
    const historyPayload = [
      ...displayMessages.map((m) => ({ role: m.role, content: m.content })),
      { role: 'user' as const, content: text },
    ];
    setMessages(nextMessages);

    const draftAttSid = qaAttach.draftAttachmentSid;
    if (draftAttSid) qaAttach.markDraftPromoted(draftAttSid);
    await startQaRun({
      runKey,
      sessionId: sid,
      attachmentSessionId: draftAttSid,
      modelId: selectedModelId ?? undefined,
      initialMessages: nextMessages,
      historyPayload,
      scopes: lockedScopesSnapshot,
      webSearchEnabled: webSearchSnapshot,
      assistantMsgId: asstId,
      title: text.slice(0, 28),
      onSessionsRefresh: async (resolvedSid) => {
        try {
          setSessions((await apiClient.listAgentSessions()).sessions ?? []);
          if (resolvedSid) void qaAttach.refreshAttachments(resolvedSid);
        } catch { /* Ignore */ }
      },
    });
  };

  return {
    showSessionCol,
    setShowSessionCol: (next: boolean | ((prev: boolean) => boolean)) => {
      setShowSessionCol((prev) => {
        const resolved = typeof next === 'function' ? next(prev) : next;
        setQaViewState({ showSessionCol: resolved });
        return resolved;
      });
    },
    showCanvas,
    setShowCanvas,
    sessions,
    activeSessionId: effectiveSessionId,
    streamingSessionIds,
    messages: displayMessages,
    selectedScopes: displayScopes,
    selectedModuleId,
    panoramaCoverage,
    versionChoiceByDomain,
    scopeSyncError,
    isLocked,
    inConversation,
    webSearchEnabled: displayWebSearchEnabled,
    input,
    setInput,
    streaming,
    litRequest: canvasLit.litRequest,
    setLitRequest: canvasLit.setLitRequest,
    messagesEndRef,
    termNameByCode,
    starterPrompts,
    parsedByMsgId: canvasLit.parsedByMsgId,
    activeAssistantMsg: canvasLit.activeAssistantMsg,
    activeParsedRich: canvasLit.activeParsedRich,
    activeCitations: canvasLit.activeCitations,
    activeCanvasTab: canvasLit.activeCanvasTab,
    focusedFigureId: canvasLit.focusedFigureId,
    highlightedRef: canvasLit.highlightedRef,
    boundTurnLabel: canvasLit.boundTurnLabel,
    getDomainDisplayName,
    formatCompactScopes,
    handleSelectCanvasTab: canvasLit.handleSelectCanvasTab,
    handleSelectFigureAnchor: canvasLit.handleSelectFigureAnchor,
    handleBindTurnToCanvas: canvasLit.handleBindTurnToCanvas,
    handleResetToLatestTurn: canvasLit.handleResetToLatestTurn,
    handleSelectSession,
    handleStartNewDraft,
    handlePinSession,
    handleRenameSession,
    handleDeleteSession,
    qaAttachments: qaAttach.attachments,
    uploadingAttachment: qaAttach.uploading,
    uploadAttachmentError: qaAttach.uploadError,
    dismissUploadAttachmentError: () => qaAttach.setUploadError(null),
    qaFileInputRef: qaAttach.fileInputRef,
    handleUploadQaFiles: qaAttach.handleUploadFiles,
    handleRemoveQaAttachment: qaAttach.handleRemoveAttachment,
    handleToggleWebSearch,
    handleToggleScopeDomain,
    handleSelectModule,
    handleChangeScopeVersion,
    handleSend,
    handleStop: () => {
      const targetKey = activeRun?.runKey ?? effectiveSessionId;
      if (targetKey) stopQaRun(targetKey);
    },
    handleOpenCitationLiterature: canvasLit.handleOpenCitationLiterature,
    handleHighlightCitationRef: canvasLit.handleHighlightCitationRef,
    handleOpenInlineLiterature: canvasLit.handleOpenInlineLiterature,
  };
}
