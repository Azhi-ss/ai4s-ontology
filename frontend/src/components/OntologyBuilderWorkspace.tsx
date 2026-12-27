import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient } from '../api/client';
import { useInlineModelSelector } from '../hooks/useInlineModelSelector';
import {
  getAgentRunSnapshot,
  getRunningBuilderSessionIds,
  setBuilderViewState,
  syncBuilderSessionSnapshot,
  useAgentRunSnapshot,
} from '../state/agentRunManager';
import { loadLastSessionId } from '../state/sessionStorageScope';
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
import { QaSplitResizer, useSplitPaneRatio } from './chat/QaSplitResizer';
import { BuilderCanvasPane } from './builder/BuilderCanvasPane';
import { BuilderMessageStream } from './builder/BuilderMessageStream';
import {
  BuilderSessionSidebar,
  SESSION_STATUS_LABELS,
} from './builder/BuilderSessionSidebar';
import { BuilderWorkspaceToolbar } from './builder/BuilderWorkspaceToolbar';
import { BuilderSwitchTargetModal } from './builder/BuilderSwitchTargetModal';
import { BuilderStatusBanners } from './builder/BuilderStatusBanners';
import {
  buildBuilderStarterPrompts,
  type LegacyBuilderBridgeRequest,
} from './builder/builderTargetHelpers';
import { useBuilderDraftActions } from './builder/useBuilderDraftActions';
import { useBuilderSessionActions } from './builder/useBuilderSessionActions';
import { useBuilderSessionPrefill } from './builder/useBuilderSessionPrefill';
import '../styles/builder-workspace-clean.css';
import '../styles/builder-canvas-clean.css';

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
  const modelSel = useInlineModelSelector();
  const builderSplit = useSplitPaneRatio({
    storageKey: 'builder-split-left-pct',
    defaultPct: 56,
  });
  const [showSessionCol, setShowSessionCol] = useState(() => runSnap.builderView.showSessionCol);
  const [showCanvas, setShowCanvas] = useState(false);
  const [_userCollapsedCanvas, setUserCollapsedCanvas] = useState(false);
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
  const [draftColdIdIsCustom, setDraftColdIdIsCustom] = useState<boolean>(false);
  const [draftColdDomainName, setDraftColdDomainName] = useState<string>('');
  const [draftTargetModuleIds, setDraftTargetModuleIds] = useState<AtlasModuleId[]>(['M2']);
  const [panoramaCoverage, setPanoramaCoverage] = useState<PanoramaCoverageResponse | null>(null);
  const [creatingSession, setCreatingSession] = useState(false);
  const [switchTargetOpen, setSwitchTargetOpen] = useState(false);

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
  const isServerRunning =
    effectiveSession?.status === 'extracting' || effectiveSession?.status === 'searching';
  const runningTurn = isStartingTurn || Boolean(activeRun?.runningTurn) || isServerRunning;
  const stoppingTurn = Boolean(activeRun?.stopping);
  const stoppedNotice = activeRun?.stoppedNotice ?? null;
  const liveStageLabel =
    activeRun?.liveStageLabel ||
    (isServerRunning ? effectiveSession?.stage_label || '后台建本体执行中（可点击停止生成）' : '');
  const liveLogs = activeRun?.liveLogs ?? [];
  const liveMetrics = activeRun?.liveMetrics ?? null;
  const lockConflict = activeRun?.lockConflict ?? null;
  const effectiveErrorBanner = errorBanner ?? activeRun?.errorBanner ?? null;

  const isTargetLocked = Boolean(
    effectiveSession &&
      (effectiveSession.target_locked || (effectiveSession.messages?.length ?? 0) > 0),
  );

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

  const draftActionsStubRef = useRef<{
    setSubmitConflict: (v: null) => void;
    setUploadNotice: (v: string | null) => void;
    pendingFiles: File[];
    handleClearPendingFiles: () => void;
  }>({
    setSubmitConflict: () => undefined,
    setUploadNotice: () => undefined,
    pendingFiles: [],
    handleClearPendingFiles: () => undefined,
  });
  const setSubmitConflictStub = useCallback((v: null) => {
    draftActionsStubRef.current.setSubmitConflict(v);
  }, []);
  const setUploadNoticeStub = useCallback((v: string | null) => {
    draftActionsStubRef.current.setUploadNotice(v);
  }, []);
  const clearPendingFilesStub = useCallback(() => {
    draftActionsStubRef.current.handleClearPendingFiles();
  }, []);
  const getPendingFilesStub = useCallback(() => draftActionsStubRef.current.pendingFiles, []);
  const handlePrefillColdDomainId = useCallback((id: string) => {
    setDraftColdDomainId(id);
    setDraftColdIdIsCustom(Boolean(id.trim()));
  }, []);

  const {
    syncFormWithSession,
    ensureSessionOnServer,
    handleConfirmSwitchTarget,
    handleConfirmCreateSession,
    handleStartNewSessionDraft,
    handleSelectSession,
    handlePinSession,
    handleRenameSession,
    handleStopTurn,
    handleDeleteSession,
    executeTurn,
  } = useBuilderSessionActions({
    domains,
    currentDomainId,
    currentVersion,
    sessions,
    activeSession,
    effectiveSession,
    isTargetLocked,
    runningTurn,
    creatingSession,
    runningSessionIds,
    draftMode,
    draftDomainId,
    draftBaselineVersion,
    draftColdDomainId,
    draftColdIdIsCustom,
    draftColdDomainName,
    draftTargetModuleIds,
    input,
    selectedModelId: modelSel.requestModelId,
    pendingFiles: draftActionsStubRef.current.pendingFiles,
    getPendingFiles: getPendingFilesStub,
    onClearPendingFiles: clearPendingFilesStub,
    skipInitialAutoSelectRef,
    setSessions,
    setActiveSession,
    setDraftMode,
    setDraftDomainId,
    setDraftBaselineVersion,
    setDraftColdDomainId,
    setDraftColdIdIsCustom,
    setDraftColdDomainName,
    setDraftTargetModuleIds,
    setShowSessionCol,
    setShowCanvas,
    setUserCollapsedCanvas,
    setCanvasTab,
    setCreatingSession,
    setSwitchTargetOpen,
    setIsStartingTurn,
    setInput,
    setErrorBanner,
    setSubmitConflict: setSubmitConflictStub,
    setUploadNotice: setUploadNoticeStub,
  });

  const {
    uploadingFile,
    uploadNotice,
    setUploadNotice,
    pendingFiles,
    handleRemovePendingFile,
    handleClearPendingFiles,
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
  draftActionsStubRef.current = {
    setSubmitConflict,
    setUploadNotice,
    pendingFiles,
    handleClearPendingFiles,
  };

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

  const loadSessions = useCallback(
    async (preferSessionId?: string | null) => {
      try {
        const res = await apiClient.listExtractionSessions();
        const list = res.sessions ?? [];
        setSessions(list);
        const snap = getAgentRunSnapshot();
        const targetSid =
          preferSessionId ?? snap.builderView.activeSessionId ?? loadLastSessionId('builder');
        if (targetSid) {
          const run = snap.builderRuns[targetSid];
          if (run?.sessionSnapshot) {
            setActiveSession(run.sessionSnapshot);
            syncFormWithSession(run.sessionSnapshot);
            if (run.runningTurn) return;
          }
          if (list.some((s) => s.session_id === targetSid)) {
            const detailRes = await apiClient.getExtractionSession(targetSid);
            syncBuilderSessionSnapshot(detailRes.session);
            setActiveSession(detailRes.session);
            syncFormWithSession(detailRes.session);
            return;
          }
        }
        if (!activeSession && !skipInitialAutoSelectRef.current && list.length > 0) {
          const detailRes = await apiClient.getExtractionSession(list[0].session_id);
          if (skipInitialAutoSelectRef.current) return;
          syncBuilderSessionSnapshot(detailRes.session);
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

  useBuilderSessionPrefill({
    domains,
    currentDomainId,
    prefillRequest,
    onConsumePrefillRequest,
    legacyPrefillRequest,
    onConsumeLegacyPrefillRequest,
    skipInitialAutoSelectRef,
    setActiveSession,
    setErrorBanner,
    setSubmitConflict,
    setUploadNotice,
    setDraftMode,
    setDraftDomainId,
    setDraftBaselineVersion,
    setDraftColdDomainId: handlePrefillColdDomainId,
    setDraftColdDomainName,
    setDraftTargetModuleIds,
    setInput,
    syncFormWithSession,
  });

  useEffect(() => {
    if ((effectiveSession?.messages?.length ?? 0) > 0 || runningTurn) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [effectiveSession?.messages?.length, runningTurn, liveStageLabel]);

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
        draftTargetModuleIds,
      }),
    [draftMode, draftColdDomainName, selectedDomainInfo, draftTargetModuleIds],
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
            ? !runningTurn && effectiveSession.stage === 'stopped'
              ? '已停止生成'
              : (SESSION_STATUS_LABELS[effectiveSession.status] ?? effectiveSession.status)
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

      <BuilderStatusBanners
        lockConflict={lockConflict}
        errorBanner={effectiveErrorBanner}
        uploadNotice={uploadNotice}
        onDismissError={() => setErrorBanner(null)}
        onDismissUploadNotice={() => setUploadNotice(null)}
      />

      {/* 3-Column Layout: Left Session History | Center Multi-Turn Chat | Right Real-Time Canvas */}
      <div className={gridClassName}>
        {showSessionCol && (
          <BuilderSessionSidebar
            sessions={sessions}
            activeSessionId={effectiveSession?.session_id ?? null}
            runningSessionIds={runningSessionIds}
            onStartNewSessionDraft={handleStartNewSessionDraft}
            onSelectSession={(sid) => void handleSelectSession(sid)}
            onPinSession={(sid, nextPinned) => void handlePinSession(sid, nextPinned)}
            onRenameSession={(sid, nextTitle) => void handleRenameSession(sid, nextTitle)}
            onDeleteSession={(sid) => void handleDeleteSession(sid)}
            onCollapseSidebar={() => {
              setShowSessionCol(false);
              setBuilderViewState({ showSessionCol: false });
            }}
          />
        )}

        <div
          ref={showCanvas ? builderSplit.containerRef : undefined}
          data-agent-main-stage="true"
          className={`agent-hub-main-stage builder-main-stage ${showCanvas ? 'with-canvas' : 'no-canvas'}`}
          style={
            showCanvas
              ? ({
                  '--builder-left-fr': `${builderSplit.leftPct}fr`,
                  '--builder-right-fr': `${Math.round((100 - builderSplit.leftPct) * 10) / 10}fr`,
                } as React.CSSProperties)
              : undefined
          }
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
            draftTargetModuleIds,
            panoramaCoverage,
            creatingSession,
            onStartNewSessionDraft: handleStartNewSessionDraft,
            onRequestSwitchTarget: () => {
              if (!runningTurn) setSwitchTargetOpen(true);
            },
            onChangeDraftMode: (nextMode) => {
              setDraftMode(nextMode);
              setErrorBanner(null);
            },
            onChangeDraftDomain: (nextDid) => {
              setDraftDomainId(nextDid);
              const dom = domains.find((d) => d.id === nextDid);
              if (dom) setDraftBaselineVersion(dom.head_version);
            },
            onChangeDraftBaselineVersion: setDraftBaselineVersion,
            onChangeDraftColdDomainId: (val) => {
              setDraftColdDomainId(val);
              setDraftColdIdIsCustom(Boolean(val.trim()));
            },
            onChangeDraftColdDomainName: setDraftColdDomainName,
            onChangeTargetModuleIds: setDraftTargetModuleIds,
            onConfirmCreateSession: () => void handleConfirmCreateSession(),
          }}
          turn={{
            activeSession: effectiveSession,
            privateDraft,
            latestSelectionMsgId,
            selectedCandidateCount,
            primarySlot,
            runningTurn,
            stoppingTurn,
            stoppedNotice,
            liveStageLabel,
            liveLogs,
            liveMetrics,
          }}
          composer={{
            starterPrompts,
            uploadingFile,
            pendingFiles,
            dragActive,
            input,
            agentConfig: modelSel.agentConfig,
            selectedModelValue: modelSel.selectedModelValue,
            modelOptions: modelSel.modelOptions,
            modelSelectDisabled: modelSel.switchingModel,
            onSelectModel: (val) => void modelSel.handleSelectModel(val),
            onRemovePendingFile: handleRemovePendingFile,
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
            onStopTurn: () => void handleStopTurn(),
            onLocateInAtlas,
          }}
        />

        {showCanvas && (
          <QaSplitResizer
            leftPct={builderSplit.leftPct}
            isDragging={builderSplit.isDragging}
            onPointerDown={builderSplit.handlePointerDown}
            onKeyDown={builderSplit.handleKeyDown}
            onReset={builderSplit.resetRatio}
            onUnmount={builderSplit.cancelDrag}
            testId="builder-split-resizer"
            ariaLabel="调整建本体对话区与成果画板宽度比例"
          />
        )}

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
            onCollapseCanvas={() => {
              setShowCanvas(false);
              setUserCollapsedCanvas(true);
            }}
          />
        )}
        </div>
      </div>

      <BuilderSwitchTargetModal
        open={switchTargetOpen}
        domains={domains}
        currentSession={effectiveSession}
        panoramaCoverage={panoramaCoverage}
        busy={creatingSession}
        onCancel={() => setSwitchTargetOpen(false)}
        onConfirm={(sel) => void handleConfirmSwitchTarget(sel)}
      />

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={activeSession?.domain_name || selectedDomainInfo?.display_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
