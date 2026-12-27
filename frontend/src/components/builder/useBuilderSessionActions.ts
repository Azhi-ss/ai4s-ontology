import { useCallback } from 'react';
import { apiClient } from '../../api/client';
import {
  clearBuilderRun,
  getAgentRunSnapshot,
  setBuilderViewState,
  startBuilderRun,
  stopBuilderRun,
  syncBuilderSessionSnapshot,
} from '../../state/agentRunManager';
import {
  clearSessionLocalKeys,
  saveLastSessionId,
} from '../../state/sessionStorageScope';
import type {
  AtlasModuleId,
  DomainInfo,
  ExtractionMode,
  ExtractionSessionDetail,
  ExtractionSessionSummary,
} from '../../types/ontology';
import type { SwitchTargetSelection } from './BuilderSwitchTargetModal';
import { normalizeTargetModuleIds } from './builderTargetHelpers';

interface UseBuilderSessionActionsArgs {
  domains: DomainInfo[];
  currentDomainId: string;
  currentVersion: string;
  sessions: ExtractionSessionSummary[];
  activeSession: ExtractionSessionDetail | null;
  effectiveSession: ExtractionSessionDetail | null;
  isTargetLocked: boolean;
  runningTurn: boolean;
  creatingSession: boolean;
  runningSessionIds: Set<string>;
  draftMode: ExtractionMode;
  draftDomainId: string;
  draftBaselineVersion: string;
  draftColdDomainId: string;
  draftColdIdIsCustom: boolean;
  draftColdDomainName: string;
  draftTargetModuleIds: AtlasModuleId[];
  input: string;
  selectedModelId?: string | null;
  pendingFiles?: File[];
  getPendingFiles?: () => File[];
  onClearPendingFiles?: () => void;
  skipInitialAutoSelectRef: React.MutableRefObject<boolean>;
  setSessions: React.Dispatch<React.SetStateAction<ExtractionSessionSummary[]>>;
  setActiveSession: React.Dispatch<React.SetStateAction<ExtractionSessionDetail | null>>;
  setDraftMode: (mode: ExtractionMode) => void;
  setDraftDomainId: (id: string) => void;
  setDraftBaselineVersion: (ver: string) => void;
  setDraftColdDomainId: (id: string) => void;
  setDraftColdIdIsCustom: (custom: boolean) => void;
  setDraftColdDomainName: (name: string) => void;
  setDraftTargetModuleIds: (mods: AtlasModuleId[]) => void;
  setShowSessionCol: (v: boolean) => void;
  setShowCanvas: (v: boolean) => void;
  setUserCollapsedCanvas: (v: boolean) => void;
  setCanvasTab: (tab: 'graph' | 'terms' | 'materials') => void;
  setCreatingSession: (v: boolean) => void;
  setSwitchTargetOpen: (v: boolean) => void;
  setIsStartingTurn: (v: boolean) => void;
  setInput: (v: string) => void;
  setErrorBanner: (v: string | null) => void;
  setSubmitConflict: (v: null) => void;
  setUploadNotice: (v: string | null) => void;
}

export function useBuilderSessionActions(args: UseBuilderSessionActionsArgs) {
  const {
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
    selectedModelId,
    pendingFiles = [],
    getPendingFiles,
    onClearPendingFiles,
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
    setShowCanvas,
    setUserCollapsedCanvas,
    setCanvasTab,
    setCreatingSession,
    setSwitchTargetOpen,
    setIsStartingTurn,
    setInput,
    setErrorBanner,
    setSubmitConflict,
    setUploadNotice,
  } = args;

  const refreshSessionsList = useCallback(async () => {
    try {
      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch {
      // Ignore
    }
  }, [setSessions]);

  const syncFormWithSession = useCallback(
    (sess: ExtractionSessionDetail, opts?: { preserveCustomColdId?: boolean }) => {
      setDraftMode(sess.mode);
      setDraftTargetModuleIds(
        normalizeTargetModuleIds(sess.target_module_ids, sess.target_module_id),
      );
      if (sess.mode === 'incremental') {
        setDraftDomainId(sess.domain_id);
        setDraftBaselineVersion(sess.baseline_version);
        setDraftColdDomainId('');
        setDraftColdIdIsCustom(false);
      } else {
        // For unlocked cold-start sessions, do NOT lock an auto-generated slug into the custom ID input,
        // so renaming Chinese material names (e.g. 钙钛矿 -> 固态电池) re-generates a matching slug cleanly.
        if (sess.target_locked) {
          setDraftColdDomainId(sess.domain_id || '');
          setDraftColdIdIsCustom(Boolean(sess.domain_id));
        } else if (!opts?.preserveCustomColdId) {
          setDraftColdDomainId('');
          setDraftColdIdIsCustom(false);
        }
        setDraftColdDomainName(sess.domain_name || '');
      }
    },
    [
      setDraftBaselineVersion,
      setDraftColdDomainId,
      setDraftColdDomainName,
      setDraftColdIdIsCustom,
      setDraftDomainId,
      setDraftMode,
      setDraftTargetModuleIds,
    ],
  );

  const ensureSessionOnServer = async (): Promise<ExtractionSessionDetail> => {
    const explicitColdId = draftColdIdIsCustom ? draftColdDomainId.trim() : '';
    const cleanColdName = draftColdDomainName.trim();
    const targetMods =
      draftTargetModuleIds.length > 0 ? normalizeTargetModuleIds(draftTargetModuleIds) : (['M2'] as AtlasModuleId[]);
    const primaryMod = targetMods[0];

    if (activeSession) {
      if (!isTargetLocked) {
        const curMods = normalizeTargetModuleIds(
          activeSession.target_module_ids,
          activeSession.target_module_id,
        );
        const needsPatch =
          activeSession.mode !== draftMode ||
          curMods.join(',') !== targetMods.join(',') ||
          (draftMode === 'incremental' &&
            (activeSession.domain_id !== draftDomainId ||
              activeSession.baseline_version !== draftBaselineVersion)) ||
          (draftMode === 'cold_start' &&
            (activeSession.domain_name !== cleanColdName ||
              (draftColdIdIsCustom && activeSession.domain_id !== explicitColdId)));
        if (needsPatch) {
          const patched = await apiClient.patchExtractionSession(
            activeSession.session_id,
            draftMode === 'incremental'
              ? {
                  mode: 'incremental',
                  domain_id: draftDomainId,
                  baseline_version: draftBaselineVersion,
                  target_module_id: primaryMod,
                  target_module_ids: targetMods,
                }
              : {
                  mode: 'cold_start',
                  domain_id: explicitColdId,
                  domain_name: cleanColdName,
                  target_module_id: primaryMod,
                  target_module_ids: targetMods,
                },
          );
          setActiveSession(patched.session);
          syncBuilderSessionSnapshot(patched.session);
          return patched.session;
        }
      }
      return activeSession;
    }

    const created = await apiClient.createExtractionSession(
      draftMode === 'incremental'
        ? {
            mode: 'incremental',
            domain_id: draftDomainId,
            baseline_version: draftBaselineVersion,
            target_module_id: primaryMod,
            target_module_ids: targetMods,
          }
        : {
            mode: 'cold_start',
            domain_id: explicitColdId || undefined,
            domain_name: cleanColdName,
            target_module_id: primaryMod,
            target_module_ids: targetMods,
          },
    );
    setActiveSession(created.session);
    await refreshSessionsList();
    return created.session;
  };

  const drainPendingFilesIntoSession = async (
    sess: ExtractionSessionDetail,
  ): Promise<ExtractionSessionDetail> => {
    const queued = getPendingFiles ? getPendingFiles() : pendingFiles;
    if (!queued || queued.length === 0) return sess;
    let updated = sess;
    for (const file of queued) {
      const fd = new FormData();
      fd.append('file', file);
      const upRes = await apiClient.uploadExtractionSessionLiterature(updated.session_id, fd);
      updated = upRes.session;
    }
    setActiveSession(updated);
    syncBuilderSessionSnapshot(updated);
    onClearPendingFiles?.();
    setUploadNotice(`已将 ${queued.length} 份暂存文件上传至本会话材料箱。`);
    return updated;
  };

  const handleConfirmSwitchTarget = async (sel: SwitchTargetSelection) => {
    if (runningTurn || creatingSession) return;
    setCreatingSession(true);
    setErrorBanner(null);
    try {
      const nextMods = normalizeTargetModuleIds(sel.targetModuleIds);
      const created = await apiClient.createExtractionSession(
        sel.mode === 'incremental'
          ? {
              mode: 'incremental',
              domain_id: sel.domainId,
              baseline_version: sel.baselineVersion,
              target_module_id: nextMods[0] || 'M2',
              target_module_ids: nextMods.length > 0 ? nextMods : ['M2'],
            }
          : {
              mode: 'cold_start',
              domain_id: sel.coldDomainId || undefined,
              domain_name: sel.coldDomainName,
              target_module_id: nextMods[0] || 'M2',
              target_module_ids: nextMods.length > 0 ? nextMods : ['M2'],
            },
      );
      setSwitchTargetOpen(false);
      let sess = created.session;
      setActiveSession(sess);
      setBuilderViewState({ activeSessionId: sess.session_id });
      saveLastSessionId('builder', sess.session_id);
      const userEnteredSlug = sel.mode === 'cold_start' && Boolean(sel.coldDomainId.trim());
      setDraftColdDomainId(userEnteredSlug ? sel.coldDomainId.trim() : '');
      setDraftColdIdIsCustom(userEnteredSlug);
      syncFormWithSession(sess, { preserveCustomColdId: userEnteredSlug });
      setShowCanvas(false);
      setUserCollapsedCanvas(false);
      setInput('');
      sess = await drainPendingFilesIntoSession(sess);
      await refreshSessionsList();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '切换目标并创建新会话失败');
    } finally {
      setCreatingSession(false);
    }
  };

  const handleConfirmCreateSession = async () => {
    if (runningTurn || creatingSession) return;
    setCreatingSession(true);
    setErrorBanner(null);
    try {
      let sess = await ensureSessionOnServer();
      setBuilderViewState({ activeSessionId: sess.session_id });
      saveLastSessionId('builder', sess.session_id);
      sess = await drainPendingFilesIntoSession(sess);
      await refreshSessionsList();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '创建单模块建模会话失败');
    } finally {
      setCreatingSession(false);
    }
  };

  const handleStartNewSessionDraft = () => {
    skipInitialAutoSelectRef.current = true;
    setActiveSession(null);
    setBuilderViewState({ activeSessionId: null });
    saveLastSessionId('builder', null);
    setShowCanvas(false);
    setUserCollapsedCanvas(false);
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    onClearPendingFiles?.();
    setInput('');
    const dom = domains.find((d) => d.id === currentDomainId) ?? domains[0];
    setDraftMode('incremental');
    if (dom) {
      setDraftDomainId(dom.id);
      setDraftBaselineVersion(currentVersion || dom.head_version);
    }
    setDraftColdDomainId('');
    setDraftColdIdIsCustom(false);
    setDraftColdDomainName('');
    setDraftTargetModuleIds(['M2']);
  };

  const handleSelectSession = async (sessionId: string) => {
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    setBuilderViewState({ activeSessionId: sessionId });
    saveLastSessionId('builder', sessionId);
    const snap = getAgentRunSnapshot();
    const existingRun = snap.builderRuns[sessionId];
    if (existingRun?.sessionSnapshot) {
      setActiveSession(existingRun.sessionSnapshot);
      syncFormWithSession(existingRun.sessionSnapshot);
      if (existingRun.runningTurn) return;
    }
    try {
      const res = await apiClient.getExtractionSession(sessionId);
      if (getAgentRunSnapshot().builderView.activeSessionId !== sessionId) return;
      syncBuilderSessionSnapshot(res.session);
      setActiveSession(res.session);
      syncFormWithSession(res.session);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '加载建本体会话失败');
    }
  };

  const handleStopTurn = async () => {
    const sid = effectiveSession?.session_id;
    if (!sid) return;
    const stoppedSess = await stopBuilderRun(sid, refreshSessionsList);
    if (stoppedSess && getAgentRunSnapshot().builderView.activeSessionId === sid) {
      setActiveSession(stoppedSess);
      syncBuilderSessionSnapshot(stoppedSess);
    }
  };

  const handlePinSession = async (sessionId: string, nextPinned: boolean) => {
    setErrorBanner(null);
    try {
      const patched = await apiClient.patchExtractionSession(sessionId, { pinned: nextPinned });
      if (activeSession?.session_id === sessionId) {
        setActiveSession(patched.session);
        syncBuilderSessionSnapshot(patched.session);
      }
      await refreshSessionsList();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '更新置顶状态失败');
    }
  };

  const handleRenameSession = async (sessionId: string, nextTitle: string) => {
    const clean = nextTitle.trim();
    if (!clean) return;
    setErrorBanner(null);
    try {
      const patched = await apiClient.patchExtractionSession(sessionId, { title: clean });
      if (activeSession?.session_id === sessionId) {
        setActiveSession(patched.session);
        syncBuilderSessionSnapshot(patched.session);
      }
      setSessions((prev) =>
        prev.map((s) => (s.session_id === sessionId ? { ...s, title: patched.session.title } : s)),
      );
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '重命名会话失败');
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    const targetSummary = sessions.find((s) => s.session_id === sessionId);
    const needsStop =
      runningSessionIds.has(sessionId) ||
      targetSummary?.status === 'extracting' ||
      targetSummary?.status === 'searching' ||
      (effectiveSession?.session_id === sessionId &&
        (effectiveSession.status === 'extracting' || effectiveSession.status === 'searching'));
    if (needsStop) {
      await stopBuilderRun(sessionId);
    }
    clearBuilderRun(sessionId);
    clearSessionLocalKeys('builder', sessionId);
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
      let sess = await ensureSessionOnServer();
      setBuilderViewState({ activeSessionId: sess.session_id });
      saveLastSessionId('builder', sess.session_id);
      const beforeUploadCount = sess.materials?.length ?? 0;
      sess = await drainPendingFilesIntoSession(sess);
      if ((sess.materials?.length ?? 0) !== beforeUploadCount) {
        await refreshSessionsList();
      }
      const isConfirmSelectionAction = opts.action === 'start_extraction';
      const selectedIds = isConfirmSelectionAction
        ? (sess.candidate_papers ?? []).filter((c) => c.selected).map((c) => c.candidate_id)
        : undefined;
      if (opts.text === input) setInput('');
      setIsStartingTurn(false);

      await startBuilderRun({
        sessionId: sess.session_id,
        initialSession: sess,
        payload: {
          content: cleanText || '确认选文并开始建本体',
          action: opts.action ?? 'auto',
          selected_candidate_ids: selectedIds,
          model_id: selectedModelId ?? undefined,
        },
        onSessionDone: (doneSession, turnKind) => {
          if (getAgentRunSnapshot().builderView.activeSessionId === doneSession.session_id) {
            setActiveSession(doneSession);
            syncFormWithSession(doneSession);
            if (doneSession.private_draft?.draft) {
              setShowCanvas(true);
              if (turnKind === 'draft_build') setCanvasTab('graph');
            }
          }
        },
        onSessionsRefresh: refreshSessionsList,
      });
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '建本体对话轮次启动失败');
    } finally {
      setIsStartingTurn(false);
    }
  };

  return {
    refreshSessionsList,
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
  };
}
