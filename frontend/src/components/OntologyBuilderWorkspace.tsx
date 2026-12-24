import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient } from '../api/client';
import {
  clearBuilderRun,
  getAgentRunSnapshot,
  getRunningBuilderSessionIds,
  setBuilderViewState,
  startBuilderRun,
  stopBuilderRun,
  syncBuilderSessionSnapshot,
  useAgentRunSnapshot,
} from '../state/agentRunManager';
import type {
  AgentModeId,
  AtlasModuleId,
  BuilderPrefillRequest,
  DomainInfo,
  ExtractionMode,
  ExtractionSessionDetail,
  ExtractionSessionSummary,
  LiteratureOpenRequest,
  PanoramaCoverageResponse,
} from '../types/ontology';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { BuilderCanvasPane } from './builder/BuilderCanvasPane';
import { BuilderMessageStream } from './builder/BuilderMessageStream';
import {
  BuilderSessionSidebar,
  SESSION_STATUS_LABELS,
} from './builder/BuilderSessionSidebar';
import { BuilderWorkspaceToolbar } from './builder/BuilderWorkspaceToolbar';
import {
  buildBuilderStarterPrompts,
  type LegacyBuilderBridgeRequest,
} from './builder/builderTargetHelpers';
import { useBuilderDraftActions } from './builder/useBuilderDraftActions';
import '../styles/builder-workspace-clean.css';

export type { BuilderPrefillRequest, LegacyBuilderBridgeRequest };

interface OntologyBuilderWorkspaceProps {
  domains: DomainInfo[];
  currentDomainId: string;
  currentVersion: string;
  prefillRequest?: BuilderPrefillRequest | null;
  onConsumePrefillRequest?: () => void;
  legacyPrefillRequest?: LegacyBuilderBridgeRequest | null;
  onConsumeLegacyPrefillRequest?: () => void;
  onSwitchAgentMode: (mode: AgentModeId) => void;
  onBackToAgents?: () => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onOpenSubmittedDraft: (opts: {
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  }) => void;
}

export const OntologyBuilderWorkspace: React.FC<OntologyBuilderWorkspaceProps> = ({
  domains,
  currentDomainId,
  currentVersion,
  prefillRequest,
  onConsumePrefillRequest,
  legacyPrefillRequest,
  onConsumeLegacyPrefillRequest,
  onBackToAgents,
  onLocateInAtlas,
  onOpenSubmittedDraft,
}) => {
  const runSnap = useAgentRunSnapshot();
  const [showSessionCol, setShowSessionCol] = useState(() => runSnap.builderView.showSessionCol);
  const [showCanvas, setShowCanvas] = useState(false);
  const [userCollapsedCanvas, setUserCollapsedCanvas] = useState(false);
  const [canvasTab, setCanvasTab] = useState<'graph' | 'terms' | 'materials'>('graph');

  const [sessions, setSessions] = useState<ExtractionSessionSummary[]>([]);
  const [activeSession, setActiveSession] = useState<ExtractionSessionDetail | null>(null);

  // Draft target controls (editable only before 1st message locks session target)
  const [draftMode, setDraftMode] = useState<ExtractionMode>('incremental');
  const [draftDomainId, setDraftDomainId] = useState<string>(
    currentDomainId || domains[0]?.id || '',
  );
  const [draftBaselineVersion, setDraftBaselineVersion] = useState<string>(
    currentVersion || domains[0]?.head_version || '',
  );
  const [draftColdDomainId, setDraftColdDomainId] = useState<string>('');
  const [draftColdDomainName, setDraftColdDomainName] = useState<string>('');
  const [draftTargetModuleId, setDraftTargetModuleId] = useState<AtlasModuleId | ''>('M2');
  const [panoramaCoverage, setPanoramaCoverage] = useState<PanoramaCoverageResponse | null>(null);
  const [creatingSession, setCreatingSession] = useState(false);

  const [input, setInput] = useState('');
  const [isStartingTurn, setIsStartingTurn] = useState(false);

  const [dragActive, setDragActive] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const skipInitialAutoSelectRef = useRef<boolean>(
    Boolean(prefillRequest || legacyPrefillRequest),
  );

  const runningSessionIds = useMemo(
    () => getRunningBuilderSessionIds(runSnap),
    [runSnap],
  );
  const activeRun = activeSession
    ? runSnap.builderRuns[activeSession.session_id] ?? null
    : null;
  const effectiveSession = activeRun?.sessionSnapshot ?? activeSession;
  const runningTurn = isStartingTurn || Boolean(activeRun?.runningTurn);
  const liveStageLabel = activeRun?.liveStageLabel ?? '';
  const liveLogs = activeRun?.liveLogs ?? [];
  const liveMetrics = activeRun?.liveMetrics ?? null;
  const lockConflict = activeRun?.lockConflict ?? null;
  const effectiveErrorBanner = errorBanner ?? activeRun?.errorBanner ?? null;

  const isTargetLocked = Boolean(
    effectiveSession &&
      (effectiveSession.target_locked || (effectiveSession.messages?.length ?? 0) > 0),
  );

  const ensureSessionOnServer = async (): Promise<ExtractionSessionDetail> => {
    if (activeSession) {
      if (!isTargetLocked) {
        const curMod = activeSession.target_module_id || '';
        const needsPatch =
          activeSession.mode !== draftMode ||
          curMod !== draftTargetModuleId ||
          (draftMode === 'incremental' &&
            (activeSession.domain_id !== draftDomainId ||
              activeSession.baseline_version !== draftBaselineVersion)) ||
          (draftMode === 'cold_start' &&
            (activeSession.domain_name !== draftColdDomainName.trim() ||
              (draftColdDomainId.trim() && activeSession.domain_id !== draftColdDomainId.trim())));
        const targetMod = draftTargetModuleId || 'M2';
        if (needsPatch) {
          const patched = await apiClient.patchExtractionSession(
            activeSession.session_id,
            draftMode === 'incremental'
              ? { mode: 'incremental', domain_id: draftDomainId, baseline_version: draftBaselineVersion, target_module_id: targetMod }
              : { mode: 'cold_start', domain_id: draftColdDomainId.trim(), domain_name: draftColdDomainName.trim(), target_module_id: targetMod },
          );
          setActiveSession(patched.session);
          return patched.session;
        }
      }
      return activeSession;
    }

    const targetMod = draftTargetModuleId || 'M2';
    const created = await apiClient.createExtractionSession(
      draftMode === 'incremental'
        ? { mode: 'incremental', domain_id: draftDomainId, baseline_version: draftBaselineVersion, target_module_id: targetMod }
        : { mode: 'cold_start', domain_id: draftColdDomainId.trim() || undefined, domain_name: draftColdDomainName.trim(), target_module_id: targetMod },
    );
    setActiveSession(created.session);
    const listRes = await apiClient.listExtractionSessions();
    setSessions(listRes.sessions ?? []);
    return created.session;
  };

  const handleConfirmCreateSession = async () => {
    if (runningTurn || creatingSession) return;
    setCreatingSession(true);
    setErrorBanner(null);
    try {
      const sess = await ensureSessionOnServer();
      setBuilderViewState({ activeSessionId: sess.session_id });
      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '创建单模块建模会话失败');
    } finally {
      setCreatingSession(false);
    }
  };

  const setActiveSessionAndSync = useCallback(
    (
      updater:
        | ExtractionSessionDetail
        | null
        | ((prev: ExtractionSessionDetail | null) => ExtractionSessionDetail | null),
    ) => {
      setActiveSession((prev) => {
        const base =
          prev && runSnap.builderRuns[prev.session_id]?.sessionSnapshot
            ? runSnap.builderRuns[prev.session_id]!.sessionSnapshot
            : prev;
        const next = typeof updater === 'function' ? updater(base) : updater;
        if (next) {
          syncBuilderSessionSnapshot(next);
        }
        return next;
      });
    },
    [runSnap.builderRuns],
  );

  const {
    uploadingFile,
    uploadNotice,
    setUploadNotice,
    submittingDraft,
    submitConflict,
    setSubmitConflict,
    excludedSet,
    handleUploadFiles,
    handleToggleCandidatePaper,
    handleToggleExcludedCode,
    handleResetExcludedCodes,
    handleSubmitForAudit,
  } = useBuilderDraftActions({
    activeSession: effectiveSession,
    runningTurn,
    fileInputRef,
    ensureSessionOnServer,
    setActiveSession: setActiveSessionAndSync,
    setSessions,
    setShowCanvas,
    setCanvasTab,
    setErrorBanner,
  });

  const selectedDomainInfo = useMemo(
    () => domains.find((d) => d.id === draftDomainId) ?? domains[0] ?? null,
    [domains, draftDomainId],
  );

  useEffect(() => {
    if (!draftDomainId && domains.length > 0) {
      const target = domains.find((d) => d.id === currentDomainId) ?? domains[0];
      setDraftDomainId(target.id);
      setDraftBaselineVersion(currentVersion || target.head_version);
    }
  }, [domains, currentDomainId, currentVersion, draftDomainId]);

  const syncFormWithSession = useCallback((sess: ExtractionSessionDetail) => {
    setDraftMode(sess.mode);
    setDraftTargetModuleId((sess.target_module_id as AtlasModuleId | '') || '');
    if (sess.mode === 'incremental') {
      setDraftDomainId(sess.domain_id);
      setDraftBaselineVersion(sess.baseline_version);
      setDraftColdDomainId('');
    } else {
      setDraftColdDomainId(sess.domain_id || '');
      setDraftColdDomainName(sess.domain_name || '');
    }
    const hasContent =
      (sess.materials?.length ?? 0) > 0 || Boolean(sess.private_draft?.draft);
    if (hasContent) {
      setShowCanvas(true);
      setUserCollapsedCanvas(false);
    }
  }, []);

  const loadSessions = useCallback(
    async (preferSessionId?: string | null) => {
      try {
        const res = await apiClient.listExtractionSessions();
        const list = res.sessions ?? [];
        setSessions(list);
        const snap = getAgentRunSnapshot();
        const targetSid = preferSessionId ?? snap.builderView.activeSessionId;
        if (targetSid) {
          const run = snap.builderRuns[targetSid];
          if (run?.sessionSnapshot) {
            setActiveSession(run.sessionSnapshot);
            syncFormWithSession(run.sessionSnapshot);
            if (run.runningTurn) return;
          }
          if (list.some((s) => s.session_id === targetSid)) {
            const detailRes = await apiClient.getExtractionSession(targetSid);
            setActiveSession(detailRes.session);
            syncFormWithSession(detailRes.session);
            return;
          }
        }
        if (!activeSession && !skipInitialAutoSelectRef.current && list.length > 0) {
          const detailRes = await apiClient.getExtractionSession(list[0].session_id);
          if (skipInitialAutoSelectRef.current) return;
          setActiveSession(detailRes.session);
          setBuilderViewState({ activeSessionId: detailRes.session.session_id });
          syncFormWithSession(detailRes.session);
        }
      } catch {
        // Keep builder UI resilient
      }
    },
    [activeSession, syncFormWithSession],
  );

  useEffect(() => {
    void loadSessions();
    apiClient.getPanoramaCoverage().then(setPanoramaCoverage).catch(() => undefined);
  }, []);

  // V1 Panorama / QA Redirect prefill (BuilderPrefillRequest)
  useEffect(() => {
    if (!prefillRequest) return;
    if (prefillRequest.domain_id && domains.length === 0) return;
    skipInitialAutoSelectRef.current = true;
    setActiveSession(null);
    setBuilderViewState({ activeSessionId: null });
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    setDraftTargetModuleId(prefillRequest.target_module_id);
    const matchedDom = prefillRequest.domain_id
      ? domains.find((d) => d.id === prefillRequest.domain_id)
      : undefined;
    if (matchedDom) {
      setDraftMode('incremental');
      setDraftDomainId(matchedDom.id);
      setDraftBaselineVersion(matchedDom.head_version);
      setDraftColdDomainId('');
      setDraftColdDomainName('');
    } else if (prefillRequest.domain_id || prefillRequest.domain_name) {
      setDraftMode('cold_start');
      setDraftColdDomainId(prefillRequest.domain_id || '');
      setDraftColdDomainName(prefillRequest.domain_name || '');
    }
    if (prefillRequest.topic) setInput(prefillRequest.topic);
    onConsumePrefillRequest?.();
  }, [prefillRequest, domains, onConsumePrefillRequest, setSubmitConflict, setUploadNotice]);

  // Legacy bridge & Releases "回到原建本体对话"
  useEffect(() => {
    if (!legacyPrefillRequest) return;
    skipInitialAutoSelectRef.current = true;
    if (legacyPrefillRequest.openSessionId) {
      const targetSid = legacyPrefillRequest.openSessionId;
      onConsumeLegacyPrefillRequest?.();
      apiClient
        .getExtractionSession(targetSid)
        .then((res) => {
          setActiveSession(res.session);
          syncFormWithSession(res.session);
          setErrorBanner(null);
          setSubmitConflict(null);
        })
        .catch((err: unknown) => {
          setErrorBanner(err instanceof Error ? err.message : '加载原建本体对话失败');
        });
      return;
    }
    setActiveSession(null);
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    const nextMode = legacyPrefillRequest.mode ?? 'incremental';
    setDraftMode(nextMode);
    if (nextMode === 'incremental') {
      const dom =
        domains.find((d) => d.id === legacyPrefillRequest.domainId) ??
        domains.find((d) => d.id === currentDomainId) ??
        domains[0];
      if (dom) {
        setDraftDomainId(dom.id);
        setDraftBaselineVersion(
          legacyPrefillRequest.baselineVersion &&
            dom.release_versions.includes(legacyPrefillRequest.baselineVersion)
            ? legacyPrefillRequest.baselineVersion
            : dom.head_version,
        );
      }
    } else {
      setDraftColdDomainId('');
      setDraftColdDomainName('');
    }
    if (legacyPrefillRequest.prompt) setInput(legacyPrefillRequest.prompt);
    onConsumeLegacyPrefillRequest?.();
  }, [legacyPrefillRequest, domains, currentDomainId, onConsumeLegacyPrefillRequest, syncFormWithSession, setSubmitConflict, setUploadNotice]);

  // Auto-expand right Canvas when materials or private draft arrive (unless user manually collapsed it)
  useEffect(() => {
    if (!effectiveSession) return;
    const hasArtifacts =
      (effectiveSession.materials?.length ?? 0) > 0 ||
      Boolean(effectiveSession.private_draft?.draft);
    if (hasArtifacts && !userCollapsedCanvas) {
      setShowCanvas(true);
    }
  }, [effectiveSession, userCollapsedCanvas]);

  useEffect(() => {
    if ((effectiveSession?.messages?.length ?? 0) > 0 || runningTurn) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [effectiveSession?.messages?.length, runningTurn, liveStageLabel]);

  const handleStartNewSessionDraft = () => {
    skipInitialAutoSelectRef.current = true;
    setActiveSession(null);
    setShowSessionCol(true);
    setBuilderViewState({ activeSessionId: null, showSessionCol: true });
    setShowCanvas(false);
    setUserCollapsedCanvas(false);
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    setInput('');
    const dom = domains.find((d) => d.id === currentDomainId) ?? domains[0];
    setDraftMode('incremental');
    if (dom) {
      setDraftDomainId(dom.id);
      setDraftBaselineVersion(currentVersion || dom.head_version);
    }
    setDraftColdDomainId('');
    setDraftColdDomainName('');
    setDraftTargetModuleId('M2');
  };

  const handleSelectSession = async (sessionId: string) => {
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    setBuilderViewState({ activeSessionId: sessionId });
    const snap = getAgentRunSnapshot();
    const existingRun = snap.builderRuns[sessionId];
    if (existingRun?.sessionSnapshot) {
      setActiveSession(existingRun.sessionSnapshot);
      syncFormWithSession(existingRun.sessionSnapshot);
      if (existingRun.runningTurn) {
        return;
      }
    }
    try {
      const res = await apiClient.getExtractionSession(sessionId);
      if (getAgentRunSnapshot().builderView.activeSessionId !== sessionId) return;
      setActiveSession(res.session);
      syncFormWithSession(res.session);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '加载建本体会话失败');
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (runningSessionIds.has(sessionId)) {
      stopBuilderRun(sessionId);
    }
    clearBuilderRun(sessionId);
    try {
      await apiClient.deleteExtractionSession(sessionId);
      const nextList = sessions.filter((s) => s.session_id !== sessionId);
      setSessions(nextList);
      if (activeSession?.session_id === sessionId) {
        if (nextList.length > 0) {
          await handleSelectSession(nextList[0].session_id);
        } else {
          handleStartNewSessionDraft();
        }
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '删除建本体会话失败');
    }
  };

  const executeTurn = async (opts: {
    text: string;
    action?: 'auto' | 'search_only' | 'start_extraction' | 'refine';
  }) => {
    const cleanText = opts.text.trim();
    if ((!cleanText && opts.action !== 'start_extraction') || runningTurn) return;
    setIsStartingTurn(true);
    setErrorBanner(null);
    setSubmitConflict(null);

    try {
      const sess = await ensureSessionOnServer();
      setBuilderViewState({ activeSessionId: sess.session_id });
      const isConfirmSelectionAction = opts.action === 'start_extraction';
      const selectedIds = isConfirmSelectionAction
        ? (sess.candidate_papers ?? []).filter((c) => c.selected).map((c) => c.candidate_id)
        : undefined;
      if (opts.text === input) {
        setInput('');
      }
      setIsStartingTurn(false);

      await startBuilderRun({
        sessionId: sess.session_id,
        initialSession: sess,
        payload: {
          content: cleanText || '确认选文并开始建本体',
          action: opts.action ?? 'auto',
          selected_candidate_ids: selectedIds,
        },
        onSessionDone: (doneSession, turnKind) => {
          if (getAgentRunSnapshot().builderView.activeSessionId === doneSession.session_id) {
            setActiveSession(doneSession);
            syncFormWithSession(doneSession);
            if (doneSession.private_draft?.draft) {
              setShowCanvas(true);
              if (turnKind === 'draft_build') {
                setCanvasTab('graph');
              }
            }
          }
        },
        onSessionsRefresh: async () => {
          try {
            const listRes = await apiClient.listExtractionSessions();
            setSessions(listRes.sessions ?? []);
          } catch {
            // Ignore
          }
        },
      });
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '建本体对话轮次启动失败');
    } finally {
      setIsStartingTurn(false);
    }
  };

  const privateDraft = effectiveSession?.private_draft ?? null;
  const addedEntries = useMemo(
    () => (privateDraft?.patch.entries ?? []).filter((e) => e.op === 'add'),
    [privateDraft],
  );
  const selectedAddedCount = Math.max(0, addedEntries.length - excludedSet.size);
  const selectedCandidateCount = useMemo(
    () => (effectiveSession?.candidate_papers ?? []).filter((c) => c.selected).length,
    [effectiveSession?.candidate_papers],
  );

  // Enforce UI-SPEC v1 single `.btn-primary` per view!
  const isAwaitingConfirmCta =
    effectiveSession?.status === 'awaiting_selection' && !privateDraft;
  const isSubmitDraftPrimary =
    Boolean(privateDraft) && effectiveSession?.status !== 'submitted';
  const primarySlot: 'confirm_papers' | 'submit_draft' | 'send' = isAwaitingConfirmCta
    ? 'confirm_papers'
    : isSubmitDraftPrimary
      ? 'submit_draft'
      : 'send';

  const starterPrompts = useMemo(
    () =>
      buildBuilderStarterPrompts({
        draftMode,
        draftColdDomainName,
        selectedDomainInfo,
        draftTargetModuleId,
      }),
    [draftMode, draftColdDomainName, selectedDomainInfo, draftTargetModuleId],
  );

  const gridClassName = [
    'agent-hub-body',
    'builder-hub-body',
    showSessionCol ? 'with-sessions' : 'no-sessions',
  ].join(' ');

  const latestSelectionMsgId = useMemo(() => {
    const msgs = effectiveSession?.messages ?? [];
    for (let i = msgs.length - 1; i >= 0; i -= 1) {
      if (msgs[i].turn_kind === 'draft_build' || msgs[i].turn_kind === 'draft_refine') {
        return null;
      }
      if (msgs[i].turn_kind === 'paper_selection') {
        return msgs[i].message_id;
      }
    }
    return null;
  }, [effectiveSession?.messages]);

  return (
    <section
      className="page-surface agent-hub-shell builder-clean-root"
      data-testid="ontology-builder-workspace"
      aria-label="建本体智能体工作区"
    >
      <BuilderWorkspaceToolbar
        showSessionCol={showSessionCol}
        showCanvas={showCanvas}
        statusLabel={
          effectiveSession
            ? (SESSION_STATUS_LABELS[effectiveSession.status] ?? effectiveSession.status)
            : null
        }
        submitDraft={
          isSubmitDraftPrimary
            ? {
                disabled: submittingDraft || runningTurn || selectedAddedCount === 0,
                busy: submittingDraft,
                onClick: () => void handleSubmitForAudit(),
              }
            : null
        }
        submittedDraft={
          effectiveSession?.status === 'submitted' && effectiveSession.submitted_draft_id
            ? {
                onClick: () =>
                  onOpenSubmittedDraft({
                    domainId: effectiveSession.domain_id,
                    domainName: effectiveSession.domain_name || effectiveSession.domain_id,
                    headVersion: effectiveSession.baseline_version || '0.0.0',
                    draftId: effectiveSession.submitted_draft_id!,
                  }),
              }
            : null
        }
        onBackToAgents={onBackToAgents}
        onStartNewSessionDraft={handleStartNewSessionDraft}
        onToggleSessionCol={() =>
          setShowSessionCol((prev) => {
            const next = !prev;
            setBuilderViewState({ showSessionCol: next });
            return next;
          })
        }
        onToggleCanvas={() => {
          setShowCanvas((prev) => {
            const next = !prev;
            setUserCollapsedCanvas(!next);
            return next;
          });
        }}
      />

      {lockConflict && (
        <div
          className="surface-toolbar banner-error"
          data-testid="builder-lock-conflict-banner"
          role="alert"
        >
          <div className="stack-sm">
            <strong>409 Conflict · 当前建本体会话正在执行中</strong>
            <span>{lockConflict.message}</span>
            {lockConflict.runningJob && (
              <span className="meta-text">
                运行中任务：{lockConflict.runningJob.job_id}（
                {lockConflict.runningJob.domain_name || lockConflict.runningJob.domain_id} ·{' '}
                {lockConflict.runningJob.stage_label || lockConflict.runningJob.stage}）
              </span>
            )}
          </div>
        </div>
      )}

      {effectiveErrorBanner && (
        <div className="surface-toolbar banner-error" role="alert">
          <span>{effectiveErrorBanner}</span>
          <button type="button" onClick={() => setErrorBanner(null)}>
            关闭
          </button>
        </div>
      )}

      {uploadNotice && (
        <div
          className="surface-toolbar banner-success"
          data-testid="builder-upload-notice"
          role="status"
        >
          <span>{uploadNotice}</span>
          <button type="button" onClick={() => setUploadNotice(null)}>
            关闭
          </button>
        </div>
      )}

      {/* 3-Column Layout: Left Session History | Center Multi-Turn Chat | Right Real-Time Canvas */}
      <div className={gridClassName}>
        {showSessionCol && (
          <BuilderSessionSidebar
            sessions={sessions}
            activeSessionId={effectiveSession?.session_id ?? null}
            runningSessionIds={runningSessionIds}
            onStartNewSessionDraft={handleStartNewSessionDraft}
            onSelectSession={(sid) => void handleSelectSession(sid)}
            onDeleteSession={(sid) => void handleDeleteSession(sid)}
          />
        )}

        <div
          data-agent-main-stage="true"
          className={`agent-hub-main-stage builder-main-stage ${showCanvas ? 'with-canvas' : 'no-canvas'}`}
        >
          <BuilderMessageStream
          target={{
            domains,
            selectedDomainInfo,
            isTargetLocked,
            draftMode,
            draftDomainId,
            draftBaselineVersion,
            draftColdDomainId,
            draftColdDomainName,
            draftTargetModuleId,
            panoramaCoverage,
            creatingSession,
            onStartNewSessionDraft: handleStartNewSessionDraft,
            onChangeDraftMode: setDraftMode,
            onChangeDraftDomain: (nextDid) => {
              setDraftDomainId(nextDid);
              const dom = domains.find((d) => d.id === nextDid);
              if (dom) setDraftBaselineVersion(dom.head_version);
            },
            onChangeDraftBaselineVersion: setDraftBaselineVersion,
            onChangeDraftColdDomainId: setDraftColdDomainId,
            onChangeDraftColdDomainName: setDraftColdDomainName,
            onChangeTargetModuleId: setDraftTargetModuleId,
            onConfirmCreateSession: () => void handleConfirmCreateSession(),
          }}
          turn={{
            activeSession: effectiveSession,
            privateDraft,
            latestSelectionMsgId,
            selectedCandidateCount,
            primarySlot,
            runningTurn,
            liveStageLabel,
            liveLogs,
            liveMetrics,
          }}
          composer={{
            starterPrompts,
            uploadingFile,
            dragActive,
            input,
            fileInputRef,
            messagesEndRef,
            onUploadFiles: (files) => void handleUploadFiles(files),
            onSetDragActive: setDragActive,
            onChangeInput: setInput,
          }}
          actions={{
            onToggleCandidatePaper: (candId, checked) =>
              void handleToggleCandidatePaper(candId, checked),
            onExecuteTurn: (opts) => void executeTurn(opts),
            onStopTurn: () => {
              if (effectiveSession?.session_id) {
                stopBuilderRun(effectiveSession.session_id);
              }
            },
            onOpenMaterialsTab: () => {
              setShowCanvas(true);
              setCanvasTab('materials');
            },
            onLocateInAtlas,
          }}
        />

        {showCanvas && (
          <BuilderCanvasPane
            activeSession={effectiveSession}
            privateDraft={privateDraft}
            canvasTab={canvasTab}
            addedEntries={addedEntries}
            selectedAddedCount={selectedAddedCount}
            excludedSet={excludedSet}
            submitConflict={submitConflict}
            hasOpenLiteratureDrawer={Boolean(litRequest)}
            onChangeCanvasTab={setCanvasTab}
            onToggleExcludedCode={(code, includeTerm) =>
              void handleToggleExcludedCode(code, includeTerm)
            }
            onResetExcludedCodes={handleResetExcludedCodes}
            onOpenLiterature={setLitRequest}
          />
        )}
        </div>
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={activeSession?.domain_name || selectedDomainInfo?.display_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
