import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiClient, streamExtractionSessionMessage } from '../api/client';
import type {
  AgentModeId,
  DomainInfo,
  EvidenceAnchor,
  ExcludedDependencyItem,
  ExtractionJobMetrics,
  ExtractionMode,
  ExtractionSessionCandidatePaper,
  ExtractionSessionDetail,
  ExtractionSessionSummary,
  LiteratureOpenRequest,
  PatchEntry,
  RunningJobConflictSummary,
} from '../types/ontology';
import { AgentModeSwitcher } from './AgentModeSwitcher';
import { DraftDiffGraph } from './DraftDiffGraph';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { MarkdownAnswer } from './MarkdownAnswer';

const SESSION_STATUS_LABELS: Record<string, string> = {
  idle: '待输入议题',
  searching: '检索候选文献中',
  awaiting_selection: '待确认选文',
  extracting: '沙箱建本体执行中',
  draft_ready: '私有草稿就绪（未入待审）',
  submitted: '已提交待审',
  failed: '上次执行未完成',
};

const KIND_LABELS: Record<PatchEntry['kind'], string> = {
  entity: '实体类',
  relation: '关系类',
  attribute: '数据属性',
  parameter: '参数指标',
};

function extractEmpiricalAnchors(
  obj: Record<string, unknown> | null | undefined,
): EvidenceAnchor[] {
  if (!obj || !Array.isArray(obj.evidence)) return [];
  const anchors: EvidenceAnchor[] = [];
  for (const raw of obj.evidence) {
    if (
      raw &&
      typeof raw === 'object' &&
      typeof (raw as { source_id?: unknown }).source_id === 'string'
    ) {
      const sid = ((raw as { source_id: string }).source_id || '').trim();
      if (sid && sid !== 'S0') {
        anchors.push(raw as EvidenceAnchor);
      }
    }
  }
  return anchors;
}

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
          <aside
            className="chat-session-sidebar"
            data-testid="builder-session-sidebar"
            aria-label="建本体会话列表"
          >
            <AgentModeSwitcher
              activeMode="builder"
              onChangeMode={onSwitchAgentMode}
              disabled={runningTurn}
            />

            <button
              type="button"
              data-testid="btn-new-builder-session"
              onClick={handleStartNewSessionDraft}
              disabled={runningTurn}
            >
              新建建模会话
            </button>

            <div className="chat-session-list" data-testid="builder-session-list">
              {sessions.length === 0 ? (
                <p className="meta-text">
                  暂无建本体历史会话。选定上方建模目标并输入议题（或拖拽上传论文）即可边聊边建。
                </p>
              ) : (
                sessions.map((s) => {
                  const selected = s.session_id === activeSession?.session_id;
                  const modeBadge =
                    s.mode === 'cold_start'
                      ? `冷启动 · ${s.domain_name || s.domain_id || '新领域'}`
                      : `增量 · ${s.domain_name || s.domain_id} @ ${s.baseline_version}`;
                  return (
                    <div
                      key={s.session_id}
                      className={`chat-session-item ${selected ? 'is-selected' : ''}`}
                      data-testid={`builder-session-item-${s.session_id}`}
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
                          <span className="chat-session-scope-badge wrap-anywhere">
                            {modeBadge}
                          </span>
                          <span className="meta-text">
                            {SESSION_STATUS_LABELS[s.status] ?? s.status}
                            {s.added_terms_count > 0 ? ` · +${s.added_terms_count} 项` : ''}
                          </span>
                        </div>
                      </button>
                      <button
                        type="button"
                        className="btn-ghost"
                        data-testid={`btn-delete-builder-session-${s.session_id}`}
                        aria-label={`删除建本体会话 ${s.title}`}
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

        {/* Center Multi-Turn Conversation Main Stream */}
        <div
          className="chat-main-stream"
          data-testid="builder-chat-main"
          aria-label="建本体对话主区"
        >
          {/* Target Locking Capsule Bar (A2) */}
          {isTargetLocked && activeSession ? (
            <div
              className="qa-scope-locked-bar"
              data-testid="builder-target-locked-bar"
              role="region"
              aria-label="已锁定建模目标"
            >
              <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
                <span className="field-label">已锁定目标：</span>
                <span className="tag tag-selected">
                  {activeSession.mode === 'cold_start'
                    ? `从零建新领域 · ${activeSession.domain_name || activeSession.domain_id} (V0.1 冷启动)`
                    : `已有领域增量 · ${activeSession.domain_name || activeSession.domain_id} @ ${activeSession.baseline_version}`}
                </span>
              </div>
              <button
                type="button"
                data-testid="btn-builder-switch-target-new"
                onClick={handleStartNewSessionDraft}
                disabled={runningTurn}
              >
                新建会话切换目标
              </button>
            </div>
          ) : (
            <div
              className="builder-target-picker"
              data-testid="builder-target-picker"
              role="region"
              aria-label="选择建模目标"
            >
              <div className="row-wrap" style={{ flex: '1 1 auto' }}>
                <span className="field-label">建模目标：</span>
                <button
                  type="button"
                  data-testid="builder-mode-incremental"
                  className={`builder-target-pill ${
                    draftMode === 'incremental' ? 'is-selected' : ''
                  }`}
                  aria-pressed={draftMode === 'incremental'}
                  disabled={runningTurn || domains.length === 0}
                  onClick={() => setDraftMode('incremental')}
                >
                  已有领域增量
                </button>
                <button
                  type="button"
                  data-testid="builder-mode-cold-start"
                  className={`builder-target-pill ${
                    draftMode === 'cold_start' ? 'is-selected' : ''
                  }`}
                  aria-pressed={draftMode === 'cold_start'}
                  disabled={runningTurn}
                  onClick={() => setDraftMode('cold_start')}
                >
                  从零建新领域
                </button>

                {draftMode === 'incremental' ? (
                  <>
                    <select
                      aria-label="增量目标领域"
                      data-testid="builder-target-domain-select"
                      className="header-select"
                      value={draftDomainId}
                      disabled={runningTurn}
                      onChange={(e) => {
                        const nextDid = e.target.value;
                        setDraftDomainId(nextDid);
                        const dom = domains.find((d) => d.id === nextDid);
                        if (dom) setDraftBaselineVersion(dom.head_version);
                      }}
                    >
                      {domains.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.display_name}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="锁定基线版本"
                      data-testid="builder-target-version-select"
                      className="header-select"
                      value={draftBaselineVersion}
                      disabled={runningTurn}
                      onChange={(e) => setDraftBaselineVersion(e.target.value)}
                    >
                      {(selectedDomainInfo?.release_versions?.length
                        ? selectedDomainInfo.release_versions
                        : [draftBaselineVersion]
                      ).map((ver) => (
                        <option key={ver} value={ver}>
                          基线 {ver}
                        </option>
                      ))}
                    </select>
                  </>
                ) : (
                  <input
                    type="text"
                    aria-label="目标新领域名称"
                    data-testid="builder-cold-domain-name-input"
                    className="builder-cold-input"
                    value={draftColdDomainName}
                    disabled={runningTurn}
                    onChange={(e) => setDraftColdDomainName(e.target.value)}
                    placeholder="可选填新领域名（如：镁合金），留空由首句自动归纳"
                  />
                )}
              </div>
              <span className="meta-text">发送首句后锁定</span>
            </div>
          )}

          {/* Conversation Scroll Stream */}
          <div className="chat-messages-scroll" data-testid="builder-message-list">
            {!activeSession || (activeSession.messages?.length ?? 0) === 0 ? (
              <div className="stack-md">
                <div className="subtle-region stack-sm">
                  <strong>两段式对话建本体（支持选文确认与多轮原位精修）</strong>
                  <p className="meta-text prose-measure">
                    1. 提出建模议题或上传本地 PDF/XML 文献，智能体默认先调用四源开放学术检索（OpenAlex / Europe PMC / Crossref / arXiv）返回候选论文卡片供你核对（若首句明确“直接抽完初稿”则一步直通）；
                    <br />
                    2. 确认选文后，在禁公网直连的 Seatbelt 沙箱内运行 FreeHand 建模与 G01–G11 逐字引句及独立复核，产出会话私有草稿到右侧工作台；
                    <br />
                    3. 可无限轮口头提修改意见续接同一上下文原位打磨，满意后再点「提交为待审草稿」进入变更与发版。
                  </p>
                </div>

                <div className="chat-starter-grid">
                  {starterPrompts.map((pText, idx) => (
                    <button
                      key={idx}
                      type="button"
                      className="agent-starter-btn"
                      data-testid="builder-starter-prompt"
                      disabled={runningTurn}
                      onClick={() => void executeTurn({ text: pText })}
                    >
                      {pText}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              (activeSession.messages ?? []).map((msg) => {
                if (msg.role === 'user') {
                  return (
                    <div
                      key={msg.message_id}
                      className="agent-bubble-user"
                      data-testid="builder-msg-user"
                    >
                      {msg.content}
                    </div>
                  );
                }

                const isInteractiveSelection =
                  msg.turn_kind === 'paper_selection' &&
                  msg.message_id === latestSelectionMsgId &&
                  activeSession.status === 'awaiting_selection';

                const cardsToRender: ExtractionSessionCandidatePaper[] = isInteractiveSelection
                  ? activeSession.candidate_papers ?? []
                  : msg.candidate_papers ?? [];

                return (
                  <div
                    key={msg.message_id}
                    className="agent-bubble-assistant"
                    data-testid="builder-msg-assistant"
                  >
                    <div className="agent-answer-body" data-testid="builder-answer-body">
                      <MarkdownAnswer
                        content={msg.content}
                        citations={[]}
                        termNameByCode={new Map()}
                        onLocateInAtlas={onLocateInAtlas}
                      />
                    </div>

                    {/* Structured Candidate Paper Cards (`awaiting_selection`) */}
                    {cardsToRender.length > 0 && (
                      <div
                        className="builder-candidate-cards stack-sm"
                        data-testid="builder-candidate-cards"
                      >
                        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                          <span className="field-label">
                            候选文献清单（共 {cardsToRender.length} 篇
                            {isInteractiveSelection
                              ? ` · 已选 ${selectedCandidateCount} 篇`
                              : ''}
                            ）
                          </span>
                          {isInteractiveSelection && (
                            <span className="meta-text">
                              优先勾选含 JATS XML 或白名单 OA PDF 的文献
                            </span>
                          )}
                        </div>

                        {cardsToRender.map((cand, cIdx) => {
                          const checked = Boolean(cand.selected);
                          return (
                            <label
                              key={cand.candidate_id}
                              className={`builder-candidate-card ${
                                checked ? 'is-selected' : ''
                              }`}
                              data-testid="builder-candidate-card"
                            >
                              <input
                                type="checkbox"
                                data-testid={`chk-builder-cand-${cIdx}`}
                                checked={checked}
                                disabled={!isInteractiveSelection || runningTurn}
                                onChange={(e) =>
                                  void handleToggleCandidatePaper(
                                    cand.candidate_id,
                                    e.target.checked,
                                  )
                                }
                              />
                              <div className="stack-sm" style={{ minWidth: 0, flex: '1 1 auto' }}>
                                <div
                                  className="row-wrap"
                                  style={{ justifyContent: 'space-between' }}
                                >
                                  <strong className="wrap-anywhere">{cand.title}</strong>
                                  <span
                                    className={`tag ${
                                      cand.fetchable_via_whitelist
                                        ? 'tag-success'
                                        : 'tag-warning'
                                    }`}
                                  >
                                    {cand.oa_status_label}
                                  </span>
                                </div>
                                <div className="row-wrap meta-text">
                                  {cand.year && <span>{cand.year}</span>}
                                  {cand.journal && <span>· {cand.journal}</span>}
                                  {cand.sources_hit.length > 0 && (
                                    <span>· 来源：{cand.sources_hit.join(' / ')}</span>
                                  )}
                                  {cand.doi && (
                                    <span className="code-id wrap-anywhere">
                                      · DOI: {cand.doi}
                                    </span>
                                  )}
                                </div>
                                <p className="meta-text wrap-anywhere">
                                  推荐理由：{cand.recommendation_reason}
                                </p>
                              </div>
                            </label>
                          );
                        })}

                        {isInteractiveSelection && (
                          <div
                            className="row-wrap"
                            style={{ justifyContent: 'space-between', paddingTop: '4px' }}
                          >
                            <span className="meta-text">
                              也可直接在下方输入框回复自然语言增删论文或补搜新关键词
                            </span>
                            <button
                              type="button"
                              className={
                                primarySlot === 'confirm_papers' ? 'btn-primary' : ''
                              }
                              data-testid="btn-confirm-selection-extract"
                              disabled={runningTurn || selectedCandidateCount === 0}
                              onClick={() =>
                                void executeTurn({
                                  text: `确认按已选的 ${selectedCandidateCount} 篇文献开始建本体抽取`,
                                  action: 'start_extraction',
                                })
                              }
                            >
                              确认选文并开始建本体 ({selectedCandidateCount})
                            </button>
                          </div>
                        )}
                      </div>
                    )}

                    {(msg.progress_logs?.length ?? 0) > 0 && (
                      <details className="agent-tool-trace">
                        <summary>
                          <span>执行阶段轨迹（{msg.progress_logs!.length} 条记录）</span>
                        </summary>
                        <div className="agent-tool-trace-list">
                          {msg.progress_logs!.map((lg, lIdx) => (
                            <div key={lIdx} className="meta-text wrap-anywhere">
                              {lg}
                            </div>
                          ))}
                        </div>
                      </details>
                    )}

                    {msg.metrics && (
                      <div
                        className="agent-metrics-bar"
                        data-testid="builder-turn-metrics"
                      >
                        <span>轮数 {msg.metrics.turns}</span>
                        <span>·</span>
                        <span>bash {msg.metrics.bash_calls} 次</span>
                        <span>·</span>
                        <span>
                          tokens {msg.metrics.input_tokens} / {msg.metrics.output_tokens}
                        </span>
                        <span>·</span>
                        <span>前缀缓存 {msg.metrics.cache_hit_rate_pct}%</span>
                        <span>·</span>
                        <span>耗时 {msg.metrics.elapsed_sec}s</span>
                        <span>·</span>
                        <span>费用 ${msg.metrics.cost_usd.toFixed(4)}</span>
                      </div>
                    )}
                  </div>
                );
              })
            )}

            {runningTurn && (
              <div
                className="agent-bubble-assistant"
                data-testid="builder-live-progress"
                role="status"
                aria-live="polite"
              >
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <strong>{liveStageLabel || '正在执行建本体轮次…'}</strong>
                  <span className="tag">运行中</span>
                </div>
                {liveLogs.length > 0 && (
                  <div className="stack-sm">
                    {liveLogs.slice(-4).map((lg, idx) => (
                      <p key={idx} className="meta-text wrap-anywhere">
                        {lg}
                      </p>
                    ))}
                  </div>
                )}
                {liveMetrics && (
                  <div className="agent-metrics-bar">
                    <span>轮数 {liveMetrics.turns}</span>
                    <span>·</span>
                    <span>bash {liveMetrics.bash_calls} 次</span>
                    <span>·</span>
                    <span>前缀缓存 {liveMetrics.cache_hit_rate_pct}%</span>
                    <span>·</span>
                    <span>耗时 {liveMetrics.elapsed_sec}s</span>
                  </div>
                )}
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* Chat Input Composer with Paperclip / Drag-Drop PDF/XML Upload */}
          <form
            className={`chat-composer-form ${dragActive ? 'is-drag-active' : ''}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                void handleUploadFiles(e.dataTransfer.files);
              }
            }}
            onSubmit={(e) => {
              e.preventDefault();
              void executeTurn({ text: input });
            }}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.xml,application/pdf,application/xml,text/xml"
              multiple
              data-testid="builder-upload-input"
              style={{ display: 'none' }}
              onChange={(e) => {
                if (e.target.files && e.target.files.length > 0) {
                  void handleUploadFiles(e.target.files);
                }
              }}
            />

            {(activeSession?.materials?.length ?? 0) > 0 && (
              <div className="row-wrap" data-testid="builder-attached-materials-bar">
                <span className="meta-text">材料箱 ({activeSession!.materials.length})：</span>
                {activeSession!.materials.slice(0, 4).map((mat) => (
                  <button
                    key={mat.source_id}
                    type="button"
                    className="tag"
                    data-testid={`builder-material-chip-${mat.source_id}`}
                    onClick={() => {
                      setShowCanvas(true);
                      setCanvasTab('materials');
                    }}
                  >
                    {mat.title.slice(0, 26)} ({mat.block_count}段)
                  </button>
                ))}
              </div>
            )}

            <textarea
              data-testid="builder-chat-input"
              rows={3}
              value={input}
              disabled={runningTurn}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  void executeTurn({ text: input });
                }
              }}
              placeholder={
                privateDraft
                  ? '直接口头输入修改意见（如：把某属性挪到某实体下 / 删掉过细子类 / 再查一篇论文补充指标），或拖拽 PDF/XML 上传…'
                  : activeSession?.status === 'awaiting_selection'
                    ? '回复自然语言增删候选论文、补搜新关键词，或直接回复“确认开抽”…'
                    : '输入建模议题（支持拖拽或回形针上传本地 PDF/XML 文献；默认先选文确认，也可注明“直接抽完初稿”）…'
              }
            />

            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <div className="row-wrap">
                <button
                  type="button"
                  data-testid="btn-builder-upload-trigger"
                  disabled={uploadingFile || runningTurn}
                  onClick={() => fileInputRef.current?.click()}
                >
                  {uploadingFile ? '解析上传中…' : '上传 PDF/XML'}
                </button>
                <span className="meta-text">
                  草稿打磨期间仅存于本会话私有空间，点右侧「提交为待审草稿」后才进入变更与发版
                </span>
              </div>

              <button
                type="submit"
                className={primarySlot === 'send' ? 'btn-primary' : ''}
                data-testid="btn-builder-send"
                disabled={runningTurn || !input.trim()}
              >
                {runningTurn
                  ? '执行中…'
                  : privateDraft
                    ? '发送精修指令'
                    : '发送'}
              </button>
            </div>
          </form>
        </div>

        {/* Right Real-Time Outcome Canvas */}
        {showCanvas && (
          <aside
            className="builder-canvas-pane"
            data-testid="builder-outcome-canvas"
            aria-label="建本体实时成果工作台"
          >
            <div className="builder-canvas-header">
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <div className="row-wrap">
                  <strong>实时成果工作台</strong>
                  <span
                    className={`tag ${
                      activeSession?.status === 'submitted'
                        ? 'tag-success'
                        : privateDraft
                          ? 'tag-selected'
                          : ''
                    }`}
                    data-testid="builder-session-status-badge"
                  >
                    {activeSession
                      ? SESSION_STATUS_LABELS[activeSession.status] ?? activeSession.status
                      : '未启动'}
                  </span>
                </div>

                {activeSession?.status === 'submitted' &&
                activeSession.submitted_draft_id ? (
                  <button
                    type="button"
                    data-testid="btn-goto-submitted-draft"
                    onClick={() =>
                      onOpenSubmittedDraft({
                        domainId: activeSession.domain_id,
                        domainName:
                          activeSession.domain_name || activeSession.domain_id,
                        headVersion: activeSession.baseline_version || '0.0.0',
                        draftId: activeSession.submitted_draft_id!,
                      })
                    }
                  >
                    已提交 · 前往变更与发版审定
                  </button>
                ) : privateDraft ? (
                  <button
                    type="button"
                    className={primarySlot === 'submit_draft' ? 'btn-primary' : ''}
                    data-testid="btn-submit-session-draft"
                    disabled={submittingDraft || runningTurn || selectedAddedCount === 0}
                    onClick={() => void handleSubmitForAudit()}
                  >
                    {submittingDraft ? '校验并提交中…' : '提交为待审草稿'}
                  </button>
                ) : null}
              </div>

              {submitConflict && (
                <div
                  className="banner banner-error stack-sm"
                  data-testid="builder-submit-conflict-banner"
                  role="alert"
                >
                  <strong>G01–G10 悬空依赖门禁拦截（422）</strong>
                  <span className="wrap-anywhere">{submitConflict.message}</span>
                  {submitConflict.dependencies.length > 0 && (
                    <div className="stack-sm">
                      {submitConflict.dependencies.map((dep, idx) => (
                        <span key={idx} className="meta-text code-id wrap-anywhere">
                          [{dep.rule_id || 'G04'}] {dep.code} 依赖 {dep.depends_on || '已取消项'}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div className="submode-tabs" role="tablist" aria-label="成果工作台视图">
                <button
                  type="button"
                  role="tab"
                  data-testid="builder-tab-graph"
                  aria-selected={canvasTab === 'graph'}
                  className={canvasTab === 'graph' ? 'is-selected' : ''}
                  onClick={() => setCanvasTab('graph')}
                >
                  图谱预览
                </button>
                <button
                  type="button"
                  role="tab"
                  data-testid="builder-tab-terms"
                  aria-selected={canvasTab === 'terms'}
                  className={canvasTab === 'terms' ? 'is-selected' : ''}
                  onClick={() => setCanvasTab('terms')}
                >
                  词项与复核 ({addedEntries.length})
                </button>
                <button
                  type="button"
                  role="tab"
                  data-testid="builder-tab-materials"
                  aria-selected={canvasTab === 'materials'}
                  className={canvasTab === 'materials' ? 'is-selected' : ''}
                  onClick={() => setCanvasTab('materials')}
                >
                  文献材料 ({activeSession?.materials?.length ?? 0})
                </button>
              </div>
            </div>

            <div className="builder-canvas-body">
              {canvasTab === 'graph' && (
                <div className="stack-md">
                  {!privateDraft ? (
                    <p className="meta-text">
                      确认选文并执行建本体后，此处将实时渲染会话私有草稿的增量红绿高亮图谱（或冷启动完整类树）与层级统计。
                    </p>
                  ) : (
                    <>
                      <div
                        className="subtle-region stack-sm"
                        data-testid="builder-tree-summary"
                      >
                        <div
                          className="row-wrap"
                          style={{ justifyContent: 'space-between' }}
                        >
                          <strong>类树层级与规模摘要</strong>
                          <span className="tag tag-success">
                            已选新增 +{selectedAddedCount} / {addedEntries.length} 项
                          </span>
                        </div>
                        <div className="row-wrap meta-text">
                          <span>根树 {privateDraft.tree_summary.root_count} 棵</span>
                          <span>·</span>
                          <span>均深 {privateDraft.tree_summary.avg_depth}</span>
                          <span>·</span>
                          <span>最大深度 {privateDraft.tree_summary.max_depth}</span>
                        </div>
                        <div className="row-wrap">
                          {privateDraft.tree_summary.depth_distribution.map((d) => (
                            <span key={d.depth} className="tag">
                              L{d.depth}: {d.count}
                            </span>
                          ))}
                        </div>
                        <div className="row-wrap meta-text">
                          <span>实体 {privateDraft.tree_summary.entity_count}</span>
                          <span>·</span>
                          <span>关系 {privateDraft.tree_summary.relation_count}</span>
                          <span>·</span>
                          <span>属性 {privateDraft.tree_summary.property_count}</span>
                          <span>·</span>
                          <span>指标 {privateDraft.tree_summary.parameter_count}</span>
                        </div>
                      </div>

                      <DraftDiffGraph
                        testId="builder-graph-canvas"
                        mergedBundle={privateDraft.merged_bundle}
                        patchEntries={privateDraft.patch.entries}
                        excludedCodes={excludedSet}
                        height={320}
                      />
                    </>
                  )}
                </div>
              )}

              {canvasTab === 'terms' && (
                <div className="stack-md">
                  {!privateDraft ? (
                    <p className="meta-text">
                      尚未生成草稿词项。确认选文开抽后将在此展示 G01–G10 门禁、G11 独立复核结论、逐项勾选框与可点读原文引句。
                    </p>
                  ) : (
                    <>
                      {/* G01-G10 & G11 Summary */}
                      <div
                        className="subtle-region stack-sm"
                        data-testid="builder-gate-summary"
                      >
                        <div
                          className="row-wrap"
                          style={{ justifyContent: 'space-between' }}
                        >
                          <strong>结构与逐字引句门禁 (G01–G10)</strong>
                          <span
                            className={`tag ${
                              privateDraft.gate_report.passed
                                ? 'tag-success'
                                : 'tag-error'
                            }`}
                          >
                            {privateDraft.gate_report.passed
                              ? '门禁通过'
                              : `${privateDraft.gate_report.error_count} 项错误`}
                          </span>
                        </div>
                        {(privateDraft.gate_report.errors?.length ?? 0) > 0 && (
                          <div className="stack-sm">
                            {privateDraft.gate_report.errors.map((errItem, eIdx) => (
                              <p key={eIdx} className="meta-text wrap-anywhere">
                                错误 [{errItem.rule_id}] {errItem.code ? `${errItem.code}: ` : ''}
                                {errItem.message}
                              </p>
                            ))}
                          </div>
                        )}
                        {(privateDraft.gate_report.warnings?.length ?? 0) > 0 && (
                          <div className="stack-sm">
                            {privateDraft.gate_report.warnings.map((warnItem, wIdx) => (
                              <p key={wIdx} className="meta-text wrap-anywhere">
                                提示 [{warnItem.rule_id}] {warnItem.code ? `${warnItem.code}: ` : ''}
                                {warnItem.message}
                              </p>
                            ))}
                          </div>
                        )}
                        {privateDraft.auto_review && (
                          <div
                            className="stack-sm"
                            data-testid="builder-g11-summary"
                          >
                            <div className="row-wrap">
                              <span className="tag">G11 ontology-auto-review-v1</span>
                              <span
                                className={`tag ${
                                  privateDraft.auto_review.approved
                                    ? 'tag-success'
                                    : 'tag-warning'
                                }`}
                              >
                                {privateDraft.auto_review.approved
                                  ? '独立复核通过'
                                  : '附有复核建议'}
                              </span>
                            </div>
                            {privateDraft.auto_review.reason && (
                              <p className="meta-text wrap-anywhere">
                                {privateDraft.auto_review.reason}
                              </p>
                            )}
                            {(privateDraft.auto_review.issues ?? []).map((iss, idx) => (
                              <p key={idx} className="meta-text wrap-anywhere">
                                建议：{iss}
                              </p>
                            ))}
                          </div>
                        )}
                      </div>

                      {/* Per-term checkboxes + verbatim quote buttons */}
                      <div
                        className="row-wrap"
                        style={{ justifyContent: 'space-between' }}
                        data-testid="builder-term-selection-summary"
                      >
                        <strong>
                          新增词项勾选（已选 {selectedAddedCount} / 共{' '}
                          {addedEntries.length} 项）
                        </strong>
                        {excludedSet.size > 0 && (
                          <button
                            type="button"
                            onClick={() => {
                              if (!activeSession) return;
                              setActiveSession({
                                ...activeSession,
                                excluded_codes: [],
                              });
                              void apiClient.patchExtractionSession(
                                activeSession.session_id,
                                { excluded_codes: [] },
                              );
                            }}
                          >
                            恢复全选
                          </button>
                        )}
                      </div>

                      <div className="stack-sm">
                        {addedEntries.map((entry) => {
                          const obj = (entry.after || {}) as Record<string, unknown>;
                          const checked = !excludedSet.has(entry.code);
                          const anchors = extractEmpiricalAnchors(obj);
                          return (
                            <div
                              key={entry.code}
                              className={`builder-term-card ${
                                checked ? '' : 'is-excluded'
                              }`}
                              data-testid={`builder-term-card-${entry.code}`}
                            >
                              <div
                                className="row-wrap"
                                style={{ justifyContent: 'space-between' }}
                              >
                                <label className="row-wrap" style={{ cursor: 'pointer' }}>
                                  <input
                                    type="checkbox"
                                    data-testid={`chk-builder-term-${entry.code}`}
                                    checked={checked}
                                    disabled={activeSession?.status === 'submitted'}
                                    onChange={(e) =>
                                      void handleToggleExcludedCode(
                                        entry.code,
                                        e.target.checked,
                                      )
                                    }
                                  />
                                  <strong>{String(obj.name || entry.code)}</strong>
                                  <span className="code-id meta-text">{entry.code}</span>
                                </label>
                                <span className="tag">
                                  {KIND_LABELS[entry.kind] ?? entry.kind}
                                </span>
                              </div>

                              {typeof obj.definition === 'string' && obj.definition && (
                                <p className="meta-text wrap-anywhere">
                                  {obj.definition}
                                </p>
                              )}

                              <div className="row-wrap meta-text">
                                {typeof obj.parent === 'string' && obj.parent && (
                                  <span>父类：{obj.parent}</span>
                                )}
                                {Array.isArray(obj.owners) && obj.owners.length > 0 && (
                                  <span>归属：{(obj.owners as string[]).join(', ')}</span>
                                )}
                                {Array.isArray(obj.units) && obj.units.length > 0 && (
                                  <span>单位：{(obj.units as string[]).join(' / ')}</span>
                                )}
                              </div>

                              {anchors.length > 0 &&
                                activeSession &&
                                anchors.map((anchor, qIdx) => (
                                  <button
                                    key={`${anchor.source_id}-${qIdx}`}
                                    type="button"
                                    className="builder-quote-btn"
                                    data-testid={
                                      qIdx === 0
                                        ? `btn-builder-quote-${entry.code}`
                                        : `btn-builder-quote-${entry.code}-${qIdx}`
                                    }
                                    onClick={() =>
                                      setLitRequest({
                                        domainId:
                                          activeSession.domain_id || 'pending_cold_start',
                                        sourceId: anchor.source_id,
                                        sessionId: activeSession.session_id,
                                        location: anchor.location,
                                        quote: anchor.quote,
                                        quoteKind: anchor.quote_kind,
                                      })
                                    }
                                  >
                                    <span className="meta-text">
                                      原文引句 ({anchor.source_id}
                                      {anchor.location ? ` · ${anchor.location}` : ''})：
                                    </span>
                                    <span className="wrap-anywhere">
                                      “{anchor.quote.slice(0, 140)}
                                      {anchor.quote.length > 140 ? '…' : ''}”
                                    </span>
                                  </button>
                                ))}
                            </div>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>
              )}

              {canvasTab === 'materials' && (
                <div className="stack-sm" data-testid="builder-materials-list">
                  {!activeSession || (activeSession.materials?.length ?? 0) === 0 ? (
                    <p className="meta-text">
                      本会话尚无已拉取全文或上传论文。可在左下角上传本地 PDF/XML，或在选文确认后由系统从学术白名单自动拉取开放全文。
                    </p>
                  ) : (
                    activeSession.materials.map((mat) => (
                      <div
                        key={mat.source_id}
                        className="subtle-region stack-sm"
                        data-testid={`builder-material-item-${mat.source_id}`}
                      >
                        <div
                          className="row-wrap"
                          style={{ justifyContent: 'space-between' }}
                        >
                          <strong className="wrap-anywhere">{mat.title}</strong>
                          <span className="tag">{mat.format.toUpperCase()}</span>
                        </div>
                        <div className="row-wrap meta-text">
                          <span className="code-id">{mat.source_id}</span>
                          <span>·</span>
                          <span>{mat.block_count} 段</span>
                          <span>·</span>
                          <span>{mat.status_label}</span>
                        </div>
                        {mat.doi && (
                          <span className="meta-text code-id wrap-anywhere">
                            DOI: {mat.doi}
                          </span>
                        )}
                        <div className="row-wrap">
                          <button
                            type="button"
                            data-testid={`btn-builder-open-paper-${mat.source_id}`}
                            disabled={!mat.readable && !mat.has_pdf}
                            onClick={() =>
                              setLitRequest({
                                domainId:
                                  activeSession.domain_id || 'pending_cold_start',
                                sourceId: mat.source_id,
                                sessionId: activeSession.session_id,
                                initialTab: !mat.readable && mat.has_pdf ? 'pdf' : 'text',
                                fallbackTitle: mat.title,
                                fallbackDoi: mat.doi ?? null,
                              })
                            }
                          >
                            查原文
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </aside>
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
