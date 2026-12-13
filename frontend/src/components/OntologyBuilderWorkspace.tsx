import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiClient, streamExtractionSessionMessage } from '../api/client';
import type {
  AgentModeId,
  DomainInfo,
  ExcludedDependencyItem,
  ExtractionJobMetrics,
  ExtractionMode,
  ExtractionSessionDetail,
  ExtractionSessionSummary,
  LiteratureOpenRequest,
  RunningJobConflictSummary,
} from '../types/ontology';
import { AgentModeSwitcher } from './AgentModeSwitcher';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { BuilderCanvasPane } from './builder/BuilderCanvasPane';
import { BuilderMessageStream } from './builder/BuilderMessageStream';
import {
  BuilderSessionSidebar,
  SESSION_STATUS_LABELS,
} from './builder/BuilderSessionSidebar';

export interface BuilderPrefillRequest {
  mode?: ExtractionMode;
  domainId?: string;
  baselineVersion?: string;
  prompt?: string;
  openSessionId?: string;
}

interface OntologyBuilderWorkspaceProps {
  domains: DomainInfo[];
  currentDomainId: string;
  currentVersion: string;
  prefillRequest?: BuilderPrefillRequest | null;
  onConsumePrefillRequest?: () => void;
  onSwitchAgentMode: (mode: AgentModeId) => void;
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
  onSwitchAgentMode,
  onLocateInAtlas,
  onOpenSubmittedDraft,
}) => {
  const [showSessionCol, setShowSessionCol] = useState(true);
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
  const [draftColdDomainName, setDraftColdDomainName] = useState<string>('');

  const [input, setInput] = useState('');
  const [runningTurn, setRunningTurn] = useState(false);
  const [liveStageLabel, setLiveStageLabel] = useState<string>('');
  const [liveLogs, setLiveLogs] = useState<string[]>([]);
  const [liveMetrics, setLiveMetrics] = useState<ExtractionJobMetrics | null>(null);

  const [uploadingFile, setUploadingFile] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [lockConflict, setLockConflict] = useState<{
    message: string;
    runningJob: RunningJobConflictSummary | null;
  } | null>(null);

  const [submittingDraft, setSubmittingDraft] = useState(false);
  const [submitConflict, setSubmitConflict] = useState<{
    message: string;
    excludedCodes: string[];
    affectedCodes: string[];
    dependencies: ExcludedDependencyItem[];
  } | null>(null);

  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const skipInitialAutoSelectRef = useRef<boolean>(Boolean(prefillRequest));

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
    if (sess.mode === 'incremental') {
      setDraftDomainId(sess.domain_id);
      setDraftBaselineVersion(sess.baseline_version);
    } else {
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
        if (preferSessionId) {
          const detailRes = await apiClient.getExtractionSession(preferSessionId);
          setActiveSession(detailRes.session);
          syncFormWithSession(detailRes.session);
          return;
        }
        if (!activeSession && !skipInitialAutoSelectRef.current && list.length > 0) {
          const detailRes = await apiClient.getExtractionSession(list[0].session_id);
          setActiveSession(detailRes.session);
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
  }, []);

  // Handle cross-view prefill requests (from QA "去建本体智能体补全此缺口" or Releases "回到原建本体对话")
  useEffect(() => {
    if (!prefillRequest) return;
    skipInitialAutoSelectRef.current = true;

    if (prefillRequest.openSessionId) {
      const targetSid = prefillRequest.openSessionId;
      onConsumePrefillRequest?.();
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

    // Start a fresh unsaved draft session prefilled with QA gap context
    setActiveSession(null);
    setErrorBanner(null);
    setLockConflict(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    const nextMode = prefillRequest.mode ?? 'incremental';
    setDraftMode(nextMode);
    if (nextMode === 'incremental') {
      const dom =
        domains.find((d) => d.id === prefillRequest.domainId) ??
        domains.find((d) => d.id === currentDomainId) ??
        domains[0];
      if (dom) {
        setDraftDomainId(dom.id);
        setDraftBaselineVersion(
          prefillRequest.baselineVersion &&
            dom.release_versions.includes(prefillRequest.baselineVersion)
            ? prefillRequest.baselineVersion
            : dom.head_version,
        );
      }
    } else {
      setDraftColdDomainName('');
    }
    if (prefillRequest.prompt) {
      setInput(prefillRequest.prompt);
    }
    onConsumePrefillRequest?.();
  }, [
    prefillRequest,
    domains,
    currentDomainId,
    onConsumePrefillRequest,
    syncFormWithSession,
  ]);

  // Auto-expand right Canvas when materials or private draft arrive (unless user manually collapsed it)
  useEffect(() => {
    if (!activeSession) return;
    const hasArtifacts =
      (activeSession.materials?.length ?? 0) > 0 ||
      Boolean(activeSession.private_draft?.draft);
    if (hasArtifacts && !userCollapsedCanvas) {
      setShowCanvas(true);
    }
  }, [activeSession, userCollapsedCanvas]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [activeSession?.messages?.length, runningTurn, liveStageLabel]);

  const isTargetLocked = Boolean(
    activeSession &&
      (activeSession.target_locked || (activeSession.messages?.length ?? 0) > 0),
  );

  const handleStartNewSessionDraft = () => {
    if (runningTurn) return;
    skipInitialAutoSelectRef.current = true;
    setActiveSession(null);
    setShowCanvas(false);
    setUserCollapsedCanvas(false);
    setErrorBanner(null);
    setLockConflict(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    setInput('');
    const dom = domains.find((d) => d.id === currentDomainId) ?? domains[0];
    setDraftMode('incremental');
    if (dom) {
      setDraftDomainId(dom.id);
      setDraftBaselineVersion(currentVersion || dom.head_version);
    }
    setDraftColdDomainName('');
  };

  const handleSelectSession = async (sessionId: string) => {
    if (runningTurn) return;
    setErrorBanner(null);
    setLockConflict(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    try {
      const res = await apiClient.getExtractionSession(sessionId);
      setActiveSession(res.session);
      syncFormWithSession(res.session);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '加载建本体会话失败');
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (runningTurn) return;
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

  const ensureSessionOnServer = async (): Promise<ExtractionSessionDetail> => {
    if (activeSession) {
      if (!isTargetLocked) {
        const needsPatch =
          activeSession.mode !== draftMode ||
          (draftMode === 'incremental' &&
            (activeSession.domain_id !== draftDomainId ||
              activeSession.baseline_version !== draftBaselineVersion)) ||
          (draftMode === 'cold_start' &&
            activeSession.domain_name !== draftColdDomainName.trim());
        if (needsPatch) {
          const patched = await apiClient.patchExtractionSession(
            activeSession.session_id,
            draftMode === 'incremental'
              ? {
                  mode: 'incremental',
                  domain_id: draftDomainId,
                  baseline_version: draftBaselineVersion,
                }
              : {
                  mode: 'cold_start',
                  domain_id: '',
                  domain_name: draftColdDomainName.trim(),
                },
          );
          setActiveSession(patched.session);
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
          }
        : {
            mode: 'cold_start',
            domain_name: draftColdDomainName.trim(),
          },
    );
    setActiveSession(created.session);
    const listRes = await apiClient.listExtractionSessions();
    setSessions(listRes.sessions ?? []);
    return created.session;
  };

  const handleUploadFiles = async (files: FileList | File[]) => {
    const fileArr = Array.from(files);
    if (fileArr.length === 0 || uploadingFile || runningTurn) return;
    setUploadingFile(true);
    setErrorBanner(null);
    setUploadNotice(null);
    try {
      let sess = await ensureSessionOnServer();
      const uploadedTitles: string[] = [];
      for (const file of fileArr) {
        const fd = new FormData();
        fd.append('file', file);
        const upRes = await apiClient.uploadExtractionSessionLiterature(
          sess.session_id,
          fd,
        );
        sess = upRes.session;
        uploadedTitles.push(
          `${upRes.entry.title.slice(0, 42)}（${upRes.block_count} 段）`,
        );
      }
      setActiveSession(sess);
      setShowCanvas(true);
      setCanvasTab('materials');
      setUploadNotice(`已解析入库并挂载到本会话材料箱：${uploadedTitles.join('；')}`);
      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '上传文献解析失败');
    } finally {
      setUploadingFile(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleToggleCandidatePaper = async (candidateId: string, checked: boolean) => {
    if (!activeSession || runningTurn) return;
    const nextCands = (activeSession.candidate_papers ?? []).map((c) =>
      c.candidate_id === candidateId ? { ...c, selected: checked } : c,
    );
    setActiveSession({ ...activeSession, candidate_papers: nextCands });
    const selectedIds = nextCands.filter((c) => c.selected).map((c) => c.candidate_id);
    try {
      const patched = await apiClient.patchExtractionSession(activeSession.session_id, {
        selected_candidate_ids: selectedIds,
      });
      setActiveSession(patched.session);
    } catch {
      // Keep optimistic toggle
    }
  };

  const executeTurn = async (opts: {
    text: string;
    action?: 'auto' | 'search_only' | 'start_extraction' | 'refine';
  }) => {
    const cleanText = opts.text.trim();
    if ((!cleanText && opts.action !== 'start_extraction') || runningTurn) return;
    setRunningTurn(true);
    setErrorBanner(null);
    setLockConflict(null);
    setSubmitConflict(null);
    setLiveStageLabel('正在连接建本体会话…');
    setLiveLogs([]);
    setLiveMetrics(null);

    try {
      const sess = await ensureSessionOnServer();
      const selectedIds = (sess.candidate_papers ?? [])
        .filter((c) => c.selected)
        .map((c) => c.candidate_id);
      if (opts.text === input) {
        setInput('');
      }

      await streamExtractionSessionMessage(
        sess.session_id,
        {
          content: cleanText || '确认选文并开始建本体',
          action: opts.action ?? 'auto',
          selected_candidate_ids: selectedIds.length > 0 ? selectedIds : undefined,
        },
        {
          onUserMessage: (uMsg) => {
            setActiveSession((prev) =>
              prev
                ? {
                    ...prev,
                    target_locked: true,
                    messages: [...(prev.messages ?? []), uMsg],
                  }
                : prev,
            );
          },
          onStage: (st) => {
            setLiveStageLabel(st.stage_label || st.stage);
            if (st.log) {
              setLiveLogs((prev) => [...prev.slice(-14), st.log!]);
            }
          },
          onLog: (lg) => {
            if (lg.log) {
              setLiveLogs((prev) => [...prev.slice(-14), lg.log]);
            }
          },
          onMetrics: (m) => {
            setLiveMetrics(m);
          },
          onDone: (doneRes) => {
            setActiveSession(doneRes.session);
            syncFormWithSession(doneRes.session);
            if (doneRes.session.private_draft?.draft) {
              setShowCanvas(true);
              if (doneRes.turn_kind === 'draft_build') {
                setCanvasTab('graph');
              }
            }
          },
          onError: (errEvt) => {
            if (errEvt.status === 409 || errEvt.code === 'extraction_lock_busy') {
              setLockConflict({
                message: errEvt.message,
                runningJob: (errEvt.running_job as RunningJobConflictSummary | undefined) ?? null,
              });
            } else {
              setErrorBanner(errEvt.message);
            }
            if (errEvt.session) {
              setActiveSession(errEvt.session);
            }
          },
        },
      );

      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        let runningJob: RunningJobConflictSummary | null = null;
        if (typeof err.detail === 'object' && err.detail !== null && 'detail' in err.detail) {
          const inner = (err.detail as { detail: Record<string, unknown> }).detail;
          if (inner && typeof inner.running_job === 'object' && inner.running_job !== null) {
            runningJob = inner.running_job as RunningJobConflictSummary;
          }
        }
        setLockConflict({
          message: err.message,
          runningJob,
        });
      } else {
        setErrorBanner(err instanceof Error ? err.message : '建本体对话轮次执行失败');
      }
    } finally {
      setRunningTurn(false);
      setLiveStageLabel('');
    }
  };

  const excludedSet = useMemo(
    () => new Set(activeSession?.excluded_codes ?? []),
    [activeSession?.excluded_codes],
  );

  const handleToggleExcludedCode = async (code: string, includeTerm: boolean) => {
    if (!activeSession) return;
    const next = new Set(excludedSet);
    if (includeTerm) {
      next.delete(code);
    } else {
      next.add(code);
    }
    const nextArr = Array.from(next);
    setSubmitConflict(null);
    setActiveSession({ ...activeSession, excluded_codes: nextArr });
    try {
      const patched = await apiClient.patchExtractionSession(activeSession.session_id, {
        excluded_codes: nextArr,
      });
      setActiveSession(patched.session);
    } catch {
      // Keep local selection state
    }
  };

  const handleSubmitForAudit = async () => {
    if (!activeSession || submittingDraft || runningTurn) return;
    setSubmittingDraft(true);
    setErrorBanner(null);
    setSubmitConflict(null);
    try {
      const res = await apiClient.submitExtractionSessionDraft(activeSession.session_id, {
        excluded_codes: Array.from(excludedSet),
      });
      setActiveSession(res.session);
      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.status === 422 &&
        typeof err.detail === 'object' &&
        err.detail !== null
      ) {
        const inner =
          'detail' in err.detail &&
          typeof (err.detail as { detail: unknown }).detail === 'object' &&
          (err.detail as { detail: unknown }).detail !== null
            ? ((err.detail as { detail: Record<string, unknown> }).detail)
            : (err.detail as Record<string, unknown>);
        setSubmitConflict({
          message: typeof inner.message === 'string' ? inner.message : err.message,
          excludedCodes: Array.isArray(inner.excluded_codes)
            ? (inner.excluded_codes as string[])
            : Array.from(excludedSet),
          affectedCodes: Array.isArray(inner.affected_codes)
            ? (inner.affected_codes as string[])
            : [],
          dependencies: Array.isArray(inner.dependencies)
            ? (inner.dependencies as ExcludedDependencyItem[])
            : [],
        });
        setCanvasTab('terms');
      } else {
        setErrorBanner(err instanceof Error ? err.message : '提交待审草稿失败');
      }
    } finally {
      setSubmittingDraft(false);
    }
  };

  const privateDraft = activeSession?.private_draft ?? null;
  const addedEntries = useMemo(
    () => (privateDraft?.patch.entries ?? []).filter((e) => e.op === 'add'),
    [privateDraft],
  );
  const selectedAddedCount = Math.max(0, addedEntries.length - excludedSet.size);
  const selectedCandidateCount = useMemo(
    () => (activeSession?.candidate_papers ?? []).filter((c) => c.selected).length,
    [activeSession?.candidate_papers],
  );

  // Enforce UI-SPEC v1 single `.btn-primary` per view!
  const isAwaitingConfirmCta =
    activeSession?.status === 'awaiting_selection' && !privateDraft;
  const isSubmitDraftPrimary =
    Boolean(privateDraft) &&
    activeSession?.status !== 'submitted' &&
    showCanvas;
  const primarySlot: 'confirm_papers' | 'submit_draft' | 'send' = isAwaitingConfirmCta
    ? 'confirm_papers'
    : isSubmitDraftPrimary
      ? 'submit_draft'
      : 'send';

  const starterPrompts = useMemo(() => {
    if (draftMode === 'cold_start') {
      const targetLabel = draftColdDomainName.trim() || '固态电解质';
      return [
        `从零构建${targetLabel}行业通用本体，覆盖合成制备、微观结构与电化学表征（先检索开放获取候选论文供我确认）`,
        `帮我建立镁合金挤压与时效热处理领域本体，重点提取工艺工序、显微组织与力学性能指标`,
        `构建${targetLabel}通用本体，你自己挑开放获取论文直接抽完初稿给我看`,
      ];
    }
    const dName = selectedDomainInfo?.display_name || '当前领域';
    return [
      `补充${dName}受控热调质工序与界面层表征相关通用概念，先检索候选论文供我确认`,
      `查找${dName}原料粒度与烧结致密化工艺控制相关开放获取论文，提取缺失的数据属性与带单位指标`,
      `针对${dName}表面改性与包覆均匀性检测，你自己挑论文直接抽完初稿给我看`,
    ];
  }, [draftMode, draftColdDomainName, selectedDomainInfo]);

  const gridClassName = [
    'chat-workspace-grid',
    'builder-workspace-grid',
    showSessionCol ? '' : 'no-sessions',
    showCanvas ? '' : 'no-evidence',
  ]
    .filter(Boolean)
    .join(' ');

  const latestSelectionMsgId = useMemo(() => {
    const msgs = activeSession?.messages ?? [];
    for (let i = msgs.length - 1; i >= 0; i -= 1) {
      if (msgs[i].turn_kind === 'paper_selection') {
        return msgs[i].message_id;
      }
    }
    return null;
  }, [activeSession?.messages]);

  return (
    <section
      className="page-surface"
      data-testid="ontology-builder-workspace"
      aria-label="建本体智能体工作区"
    >
      {/* Top Single-Line Status Toolbar */}
      <div className="surface-toolbar">
        <div className="row-wrap">
          {!showSessionCol && (
            <AgentModeSwitcher
              activeMode="builder"
              onChangeMode={onSwitchAgentMode}
              compact
              disabled={runningTurn}
            />
          )}
          <h2 style={{ fontSize: '16px', fontWeight: 700 }}>建本体</h2>
          <span className="tag">搜文 · 上传 · 边聊边建</span>
          <span className="tag">Seatbelt 受控白名单沙箱</span>
          {activeSession && (
            <span className="tag" data-testid="builder-toolbar-status">
              {SESSION_STATUS_LABELS[activeSession.status] ?? activeSession.status}
            </span>
          )}
        </div>

        <div className="row-wrap">
          <button
            type="button"
            data-testid="btn-toggle-builder-sessions"
            onClick={() => setShowSessionCol((prev) => !prev)}
          >
            {showSessionCol ? '收起会话栏' : '展开会话栏'}
          </button>
          <button
            type="button"
            data-testid="btn-toggle-builder-canvas"
            onClick={() => {
              setShowCanvas((prev) => {
                const next = !prev;
                setUserCollapsedCanvas(!next);
                return next;
              });
            }}
          >
            {showCanvas ? '收起成果工作台' : '展开成果工作台'}
          </button>
        </div>
      </div>

      {lockConflict && (
        <div
          className="surface-toolbar banner-error"
          data-testid="builder-lock-conflict-banner"
          role="alert"
        >
          <div className="stack-sm">
            <strong>409 Conflict · 全局单实例建本体互斥锁占用中</strong>
            <span>{lockConflict.message}</span>
            {lockConflict.runningJob && (
              <span className="meta-text">
                运行中任务：{lockConflict.runningJob.job_id}（
                {lockConflict.runningJob.domain_name || lockConflict.runningJob.domain_id} ·{' '}
                {lockConflict.runningJob.stage_label || lockConflict.runningJob.stage}）
              </span>
            )}
          </div>
          <button type="button" onClick={() => setLockConflict(null)}>
            关闭
          </button>
        </div>
      )}

      {errorBanner && (
        <div className="surface-toolbar banner-error" role="alert">
          <span>{errorBanner}</span>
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
            activeSessionId={activeSession?.session_id ?? null}
            runningTurn={runningTurn}
            onSwitchAgentMode={onSwitchAgentMode}
            onStartNewSessionDraft={handleStartNewSessionDraft}
            onSelectSession={(sid) => void handleSelectSession(sid)}
            onDeleteSession={(sid) => void handleDeleteSession(sid)}
          />
        )}

        <BuilderMessageStream
          domains={domains}
          selectedDomainInfo={selectedDomainInfo}
          activeSession={activeSession}
          privateDraft={privateDraft}
          isTargetLocked={isTargetLocked}
          draftMode={draftMode}
          draftDomainId={draftDomainId}
          draftBaselineVersion={draftBaselineVersion}
          draftColdDomainName={draftColdDomainName}
          starterPrompts={starterPrompts}
          latestSelectionMsgId={latestSelectionMsgId}
          selectedCandidateCount={selectedCandidateCount}
          primarySlot={primarySlot}
          runningTurn={runningTurn}
          liveStageLabel={liveStageLabel}
          liveLogs={liveLogs}
          liveMetrics={liveMetrics}
          uploadingFile={uploadingFile}
          dragActive={dragActive}
          input={input}
          fileInputRef={fileInputRef}
          messagesEndRef={messagesEndRef}
          onStartNewSessionDraft={handleStartNewSessionDraft}
          onChangeDraftMode={setDraftMode}
          onChangeDraftDomain={(nextDid) => {
            setDraftDomainId(nextDid);
            const dom = domains.find((d) => d.id === nextDid);
            if (dom) setDraftBaselineVersion(dom.head_version);
          }}
          onChangeDraftBaselineVersion={setDraftBaselineVersion}
          onChangeDraftColdDomainName={setDraftColdDomainName}
          onToggleCandidatePaper={(candId, checked) =>
            void handleToggleCandidatePaper(candId, checked)
          }
          onExecuteTurn={(opts) => void executeTurn(opts)}
          onUploadFiles={(files) => void handleUploadFiles(files)}
          onSetDragActive={setDragActive}
          onChangeInput={setInput}
          onOpenMaterialsTab={() => {
            setShowCanvas(true);
            setCanvasTab('materials');
          }}
          onLocateInAtlas={onLocateInAtlas}
        />

        {showCanvas && (
          <BuilderCanvasPane
            activeSession={activeSession}
            privateDraft={privateDraft}
            canvasTab={canvasTab}
            addedEntries={addedEntries}
            selectedAddedCount={selectedAddedCount}
            excludedSet={excludedSet}
            isSubmitPrimary={primarySlot === 'submit_draft'}
            submittingDraft={submittingDraft}
            runningTurn={runningTurn}
            submitConflict={submitConflict}
            onChangeCanvasTab={setCanvasTab}
            onSubmitForAudit={() => void handleSubmitForAudit()}
            onOpenSubmittedDraft={onOpenSubmittedDraft}
            onToggleExcludedCode={(code, includeTerm) =>
              void handleToggleExcludedCode(code, includeTerm)
            }
            onResetExcludedCodes={() => {
              if (!activeSession) return;
              setActiveSession({
                ...activeSession,
                excluded_codes: [],
              });
              void apiClient.patchExtractionSession(activeSession.session_id, {
                excluded_codes: [],
              });
            }}
            onOpenLiterature={setLitRequest}
          />
        )}
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={activeSession?.domain_name || selectedDomainInfo?.display_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
