import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError, apiClient } from '../api/client';
import type {
  AcademicSearchCandidate,
  AcademicSearchResponse,
  DomainInfo,
  DomainLiteratureEntry,
  ExtractionJob,
  ExtractionMode,
  LiteratureOpenRequest,
  RunningJobConflictSummary,
} from '../types/ontology';

interface OnlineExtractionWorkspaceProps {
  currentDomainId: string;
  currentDomainName: string;
  currentHeadVersion: string;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
  onOpenGeneratedDraft: (opts: {
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  }) => Promise<void> | void;
}

const PIPELINE_STAGES: Array<{ id: string; label: string }> = [
  { id: 'searching_papers', label: '四源学术搜文' },
  { id: 'fetching_papers', label: '白名单拉文核验' },
  { id: 'running_freehand', label: 'FreeHand 建本体' },
  { id: 'structural_gate_and_review', label: '门禁与 G11 复核' },
  { id: 'packaging_and_importing', label: '打包与草稿入库' },
];

const STAGE_ORDER: Record<string, number> = {
  queued: 0,
  initializing: 0,
  searching_papers: 1,
  fetching_papers: 2,
  running_freehand: 3,
  structural_gate_and_review: 4,
  packaging_and_importing: 5,
  completed: 6,
};

const JOB_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

function candidateKey(c: AcademicSearchCandidate, idx: number): string {
  return c.doi || c.pmcid || c.arxiv_id || `${c.title}-${idx}`;
}

export const OnlineExtractionWorkspace: React.FC<OnlineExtractionWorkspaceProps> = ({
  currentDomainId,
  currentDomainName,
  currentHeadVersion,
  onOpenLiterature,
  onOpenGeneratedDraft,
}) => {
  const [mode, setMode] = useState<ExtractionMode>('incremental');
  const [domains, setDomains] = useState<DomainInfo[]>([]);

  // Incremental target
  const [incDomainId, setIncDomainId] = useState<string>(currentDomainId);
  const [incBaselineVersion, setIncBaselineVersion] = useState<string>(currentHeadVersion);

  // Cold-start target
  const [coldDomainId, setColdDomainId] = useState<string>('');
  const [coldDomainName, setColdDomainName] = useState<string>('');

  // Topic & boundary
  const [topic, setTopic] = useState<string>('');
  const [scopeBoundary, setScopeBoundary] = useState<string>('');
  const [allowAutoSearch, setAllowAutoSearch] = useState<boolean>(true);

  // Source 1: Online 4-source search
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [searching, setSearching] = useState<boolean>(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchResult, setSearchResult] = useState<AcademicSearchResponse | null>(null);
  const [checkedCandidateKeys, setCheckedCandidateKeys] = useState<Set<string>>(new Set());

  // Source 2: Local PDF / JATS XML upload
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [draggingFile, setDraggingFile] = useState<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);
  const [uploadFeedback, setUploadFeedback] = useState<{
    tone: 'success' | 'warning' | 'error';
    message: string;
  } | null>(null);

  // Source 3: Registered domain literature
  const [domainLit, setDomainLit] = useState<DomainLiteratureEntry[]>([]);
  const [loadingLit, setLoadingLit] = useState<boolean>(false);
  const [litFilter, setLitFilter] = useState<string>('');
  const [selectedSourceIds, setSelectedSourceIds] = useState<Set<string>>(new Set());

  // Job execution, 409 lock conflict & polling
  const [startingJob, setStartingJob] = useState<boolean>(false);
  const [jobStartError, setJobStartError] = useState<string | null>(null);
  const [lockConflict, setLockConflict] = useState<{
    message: string;
    runningJob: RunningJobConflictSummary | null;
  } | null>(null);
  const [activeJob, setActiveJob] = useState<ExtractionJob | null>(null);
  const [recentJobs, setRecentJobs] = useState<ExtractionJob[]>([]);
  const [cancellingJob, setCancellingJob] = useState<boolean>(false);

  useEffect(() => {
    if (currentDomainId && mode === 'incremental') {
      setIncDomainId((prev) => prev || currentDomainId);
    }
  }, [currentDomainId, mode]);

  useEffect(() => {
    apiClient
      .getContext()
      .then((ctx) => {
        setDomains(ctx.domains);
        if (currentDomainId) {
          const matched = ctx.domains.find((d) => d.id === currentDomainId);
          if (matched) {
            setIncDomainId(matched.id);
            setIncBaselineVersion(matched.head_version);
          }
        }
      })
      .catch(() => {
        // Resilient fallback to props
      });
  }, [currentDomainId]);

  const effectiveDomainId =
    mode === 'incremental' ? incDomainId || currentDomainId : coldDomainId.trim();

  const refreshDomainLiterature = useCallback(async (targetDid: string) => {
    const clean = targetDid.trim();
    if (!clean || !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(clean)) {
      setDomainLit([]);
      return;
    }
    setLoadingLit(true);
    try {
      const res = await apiClient.getDomainLiterature(clean);
      setDomainLit(res.entries ?? []);
    } catch {
      setDomainLit([]);
    } finally {
      setLoadingLit(false);
    }
  }, []);

  useEffect(() => {
    setSelectedSourceIds(new Set());
    if (effectiveDomainId) {
      refreshDomainLiterature(effectiveDomainId);
    } else {
      setDomainLit([]);
    }
  }, [effectiveDomainId, refreshDomainLiterature]);

  const refreshJobsList = useCallback(async () => {
    try {
      const res = await apiClient.listExtractionJobs();
      setRecentJobs(res.jobs ?? []);
      setActiveJob((prev) => {
        if (prev) {
          const updated = res.jobs.find((j) => j.job_id === prev.job_id);
          return updated ?? prev;
        }
        const running = res.jobs.find((j) => j.status === 'running' || j.status === 'queued');
        return running ?? res.jobs[0] ?? null;
      });
    } catch {
      // Keep UI resilient
    }
  }, []);

  useEffect(() => {
    refreshJobsList();
  }, [refreshJobsList]);

  useEffect(() => {
    if (!activeJob || (activeJob.status !== 'running' && activeJob.status !== 'queued')) {
      return undefined;
    }
    const timer = window.setInterval(async () => {
      try {
        const latest = await apiClient.getExtractionJob(activeJob.job_id);
        setActiveJob(latest);
        if (latest.status !== 'running' && latest.status !== 'queued') {
          setLockConflict(null);
          refreshJobsList();
          if (latest.domain_id === effectiveDomainId) {
            refreshDomainLiterature(latest.domain_id);
          }
        }
      } catch {
        // Transient network hiccup
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [activeJob, effectiveDomainId, refreshDomainLiterature, refreshJobsList]);

  const handleSelectIncDomain = (did: string) => {
    setIncDomainId(did);
    const dom = domains.find((d) => d.id === did);
    if (dom) {
      setIncBaselineVersion(dom.head_version);
    }
  };

  const handleSearchPapers = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) {
      setSearchError('请输入英文或中英文学术检索关键词。');
      return;
    }
    setSearching(true);
    setSearchError(null);
    try {
      const res = await apiClient.searchAcademicPapers({
        query: searchQuery.trim(),
        domain_id: effectiveDomainId || null,
        limit: 8,
      });
      setSearchResult(res);
      setCheckedCandidateKeys(new Set());
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : '四源学术检索失败');
    } finally {
      setSearching(false);
    }
  };

  const handleUploadLiterature = async () => {
    if (!uploadFile) {
      setUploadFeedback({ tone: 'error', message: '请先选择或拖入 PDF / JATS XML 文献文件。' });
      return;
    }
    if (!effectiveDomainId) {
      setUploadFeedback({
        tone: 'error',
        message: '冷启动模式下上传文献前，请先填写「新领域英文标识 ID」。',
      });
      return;
    }
    setUploading(true);
    setUploadFeedback(null);
    try {
      const formData = new FormData();
      formData.append('file', uploadFile);
      const res = await apiClient.uploadDomainLiterature(effectiveDomainId, formData);
      setUploadFile(null);
      await refreshDomainLiterature(effectiveDomainId);
      if (res.readable && res.entry?.source_id) {
        setSelectedSourceIds((prev) => {
          const next = new Set(prev);
          next.add(res.entry.source_id);
          return next;
        });
        setUploadFeedback({
          tone: 'success',
          message: `文献已入库并自动勾选：${res.entry.title}（${res.entry.source_id}，共 ${res.block_count} 个 [¶n] 段落块）。`,
        });
      } else {
        setUploadFeedback({
          tone: 'warning',
          message:
            res.warning ||
            `检测到不可读扫描件（unreadable_scan）：${res.entry.source_id}，仅支持原版 PDF 预览，不可用于逐字引文抽取。`,
        });
      }
    } catch (err) {
      setUploadFeedback({
        tone: 'error',
        message: err instanceof Error ? err.message : '上传文献失败',
      });
    } finally {
      setUploading(false);
    }
  };

  const handleStartExtraction = async () => {
    setJobStartError(null);
    setLockConflict(null);
    if (!effectiveDomainId) {
      setJobStartError('请先填写有效的领域标识 ID（如 titanium）。');
      return;
    }
    if (mode === 'cold_start' && !coldDomainName.trim()) {
      setJobStartError('新领域从零冷启动模式下请填写新领域中文名称。');
      return;
    }
    if (!topic.trim()) {
      setJobStartError('请填写本次建本体议题与核心研究问题。');
      return;
    }

    const chosenCandidates = (searchResult?.results ?? []).filter((cand, idx) =>
      checkedCandidateKeys.has(candidateKey(cand, idx)),
    );

    setStartingJob(true);
    try {
      const created = await apiClient.createExtractionJob({
        mode,
        domain_id: effectiveDomainId,
        domain_name: mode === 'cold_start' ? coldDomainName.trim() : undefined,
        baseline_version: mode === 'incremental' ? incBaselineVersion : '0.0.0',
        topic: topic.trim(),
        scope_boundary: scopeBoundary.trim(),
        selected_source_ids: Array.from(selectedSourceIds),
        selected_search_candidates: chosenCandidates,
        allow_auto_search: allowAutoSearch,
      });
      setActiveJob(created);
      refreshJobsList();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        let running: RunningJobConflictSummary | null = null;
        let msg = err.message || '当前已有正在运行的在线抽取任务（全局单实例互斥锁占用）。';
        if (typeof err.detail === 'object' && err.detail !== null) {
          const rawDetail =
            'detail' in err.detail &&
            typeof (err.detail as { detail: unknown }).detail === 'object' &&
            (err.detail as { detail: unknown }).detail !== null
              ? ((err.detail as { detail: Record<string, unknown> }).detail)
              : (err.detail as Record<string, unknown>);
          if (typeof rawDetail.message === 'string') {
            msg = rawDetail.message;
          }
          if (rawDetail.running_job && typeof rawDetail.running_job === 'object') {
            running = rawDetail.running_job as RunningJobConflictSummary;
          }
        }
        setLockConflict({ message: msg, runningJob: running });
      } else {
        setJobStartError(err instanceof Error ? err.message : '启动在线抽取任务失败');
      }
    } finally {
      setStartingJob(false);
    }
  };

  const handleCancelJob = async (jobId: string) => {
    setCancellingJob(true);
    try {
      const cancelled = await apiClient.cancelExtractionJob(jobId);
      setActiveJob(cancelled);
      setLockConflict(null);
      await refreshJobsList();
    } catch (err) {
      setJobStartError(err instanceof Error ? err.message : '取消任务失败');
    } finally {
      setCancellingJob(false);
    }
  };

  const displayedDomainLit = useMemo(() => {
    const includedOnly = domainLit.filter((e) => e.inclusion_status === 'included');
    // Put newly uploaded papers at the top so users see them right away
    const sorted = [...includedOnly].sort((a, b) => {
      if (a.is_uploaded !== b.is_uploaded) return a.is_uploaded ? -1 : 1;
      return a.source_id.localeCompare(b.source_id);
    });
    const kw = litFilter.trim().toLowerCase();
    if (!kw) return sorted.slice(0, 40);
    return sorted
      .filter(
        (e) =>
          e.title.toLowerCase().includes(kw) ||
          e.source_id.toLowerCase().includes(kw) ||
          (e.doi || '').toLowerCase().includes(kw) ||
          e.code_number.toLowerCase().includes(kw),
      )
      .slice(0, 40);
  }, [domainLit, litFilter]);

  const selectedIncDomainInfo = domains.find((d) => d.id === incDomainId);
  const incVersionOptions = selectedIncDomainInfo?.release_versions?.length
    ? selectedIncDomainInfo.release_versions
    : [currentHeadVersion].filter(Boolean);

  // Enforce UI-SPEC §4 single solid primary CTA across the entire extraction view
  const hasReadyDraftToJump = Boolean(
    activeJob && activeJob.status === 'succeeded' && activeJob.draft_id,
  );
  const currentStageIdx = activeJob ? STAGE_ORDER[activeJob.stage] ?? 0 : -1;

  return (
    <div className="extraction-layout" data-testid="online-extraction-workspace">
      {/* Left Column: Mode, Scope & 3 Literature Channels */}
      <aside className="extraction-config-pane" aria-label="在线建本体抽取配置与文献来源">
        <div className="stack-sm">
          <span className="field-label">1. 建本体模式与基线范围</span>
          <div className="row-wrap" role="radiogroup" aria-label="抽取模式选择">
            <button
              type="button"
              data-testid="extract-mode-incremental"
              className={mode === 'incremental' ? 'is-selected' : ''}
              aria-pressed={mode === 'incremental'}
              onClick={() => setMode('incremental')}
            >
              已有领域增量抽取
            </button>
            <button
              type="button"
              data-testid="extract-mode-cold-start"
              className={mode === 'cold_start' ? 'is-selected' : ''}
              aria-pressed={mode === 'cold_start'}
              onClick={() => {
                setMode('cold_start');
                setAllowAutoSearch(true);
              }}
            >
              新领域从零冷启动建本体
            </button>
          </div>
        </div>

        {mode === 'incremental' ? (
          <div className="two-col-split">
            <div className="field-group">
              <label className="field-label" htmlFor="extract-domain-select">
                目标领域
              </label>
              <select
                id="extract-domain-select"
                data-testid="extract-domain-select"
                value={incDomainId}
                onChange={(e) => handleSelectIncDomain(e.target.value)}
              >
                {domains.length > 0 ? (
                  domains.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.display_name} ({d.id})
                    </option>
                  ))
                ) : (
                  <option value={currentDomainId}>
                    {currentDomainName} ({currentDomainId})
                  </option>
                )}
              </select>
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="extract-baseline-select">
                锁定基线版本
              </label>
              <select
                id="extract-baseline-select"
                data-testid="extract-baseline-select"
                value={incBaselineVersion}
                onChange={(e) => setIncBaselineVersion(e.target.value)}
              >
                {incVersionOptions.map((ver) => (
                  <option key={ver} value={ver}>
                    {ver}
                  </option>
                ))}
              </select>
            </div>
          </div>
        ) : (
          <div className="subtle-region stack-sm">
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <span className="field-label">新领域冷启动登记（草稿态，批准发版后正式上架）</span>
              <span className="tag tag-selected">空基线 0.0.0 → V0.1</span>
            </div>
            <div className="two-col-split">
              <div className="field-group">
                <label className="field-label" htmlFor="cold-start-domain-id">
                  新领域英文标识 ID *
                </label>
                <input
                  id="cold-start-domain-id"
                  data-testid="cold-start-domain-id"
                  type="text"
                  value={coldDomainId}
                  onChange={(e) => setColdDomainId(e.target.value)}
                  placeholder="如 titanium"
                />
              </div>
              <div className="field-group">
                <label className="field-label" htmlFor="cold-start-domain-name">
                  新领域中文名称 *
                </label>
                <input
                  id="cold-start-domain-name"
                  data-testid="cold-start-domain-name"
                  type="text"
                  value={coldDomainName}
                  onChange={(e) => setColdDomainName(e.target.value)}
                  placeholder="如 钛合金热加工工艺"
                />
              </div>
            </div>
          </div>
        )}

        <div className="field-group">
          <label className="field-label" htmlFor="extract-topic-input">
            议题与核心建模目标 *（只建行业通用概念与约束，不抽实例事实）
          </label>
          <input
            id="extract-topic-input"
            data-testid="extract-topic-input"
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="如：补充粉体预烧热处理与碳包覆层显微表征可复用概念"
          />
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="extract-boundary-input">
            范围与排除边界（可选）
          </label>
          <textarea
            id="extract-boundary-input"
            data-testid="extract-boundary-input"
            rows={2}
            value={scopeBoundary}
            onChange={(e) => setScopeBoundary(e.target.value)}
            placeholder="如：仅限材料合成与显微表征环节；具体化学试剂名称、样品批号、单次实验数值不建类"
          />
        </div>

        {/* Source Channel 1: Online 4-Source Academic Search */}
        <div className="subtle-region stack-sm">
          <span className="field-label">
            2. 文献来源 ① · 在线四源学术检索（OpenAlex / Europe PMC / Crossref / arXiv）
          </span>
          <form className="row-wrap" onSubmit={handleSearchPapers}>
            <input
              type="text"
              data-testid="lit-search-query-input"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="输入英文检索词，如 LiFePO4 carbon coating presintering"
              style={{ flex: '1 1 200px' }}
            />
            <button
              type="submit"
              data-testid="btn-lit-search"
              disabled={searching}
            >
              {searching ? '正在检索…' : '检索开放文献'}
            </button>
          </form>

          {searchError && (
            <div className="banner banner-error">
              <span className="wrap-anywhere">{searchError}</span>
            </div>
          )}

          {searchResult && (
            <div className="stack-sm" data-testid="lit-search-results">
              <div className="row-wrap meta-text" style={{ justifyContent: 'space-between' }}>
                <span>
                  去重候选 {searchResult.deduplicated_count} 篇（耗时 {searchResult.elapsed_ms} ms）
                </span>
                <span>已勾选 {checkedCandidateKeys.size} 篇</span>
              </div>
              <div className="lit-scroll-box">
                {searchResult.results.map((cand, idx) => {
                  const cKey = candidateKey(cand, idx);
                  const checked = checkedCandidateKeys.has(cKey);
                  const isExcludedManifest =
                    cand.manifest_inclusion_status === 'excluded_pending_review';
                  return (
                    <label
                      key={cKey}
                      data-testid="lit-search-candidate-card"
                      className={`lit-candidate-item ${checked ? 'is-checked' : ''}`}
                    >
                      <div className="row-wrap" style={{ alignItems: 'flex-start' }}>
                        <input
                          type="checkbox"
                          className="term-check-input"
                          data-testid={`chk-search-cand-${idx}`}
                          disabled={isExcludedManifest}
                          checked={checked && !isExcludedManifest}
                          onChange={(e) => {
                            if (isExcludedManifest) return;
                            setCheckedCandidateKeys((prev) => {
                              const next = new Set(prev);
                              if (e.target.checked) next.add(cKey);
                              else next.delete(cKey);
                              return next;
                            });
                          }}
                        />
                        <div className="stack-sm" style={{ flex: '1 1 200px', minWidth: 0 }}>
                          <strong className="wrap-anywhere" style={{ fontSize: '13px' }}>
                            {cand.title || cand.doi || '未命名文献'}
                          </strong>
                          <div className="row-wrap">
                            {cand.is_oa && <span className="tag tag-success">OA 开放获取</span>}
                            {cand.has_jats_xml && <span className="tag tag-selected">JATS XML</span>}
                            {cand.fetchable_via_whitelist && (
                              <span className="tag">白名单可拉取</span>
                            )}
                            {isExcludedManifest ? (
                              <span
                                className="tag tag-error"
                                data-testid="badge-excluded-in-manifest"
                              >
                                候选排除禁入
                              </span>
                            ) : (
                              cand.already_in_manifest && (
                                <span
                                  className="tag tag-warning"
                                  data-testid="badge-already-in-manifest"
                                >
                                  已在库内
                                </span>
                              )
                            )}
                            {cand.year && <span className="meta-text">{cand.year}</span>}
                            {cand.doi && (
                              <span className="meta-text wrap-anywhere">DOI: {cand.doi}</span>
                            )}
                          </div>
                          {cand.abstract && (
                            <p className="meta-text wrap-anywhere">
                              {cand.abstract.length > 180
                                ? `${cand.abstract.slice(0, 180)}…`
                                : cand.abstract}
                            </p>
                          )}
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* Source Channel 2: Upload Local PDF / JATS XML */}
        <div
          className={`lit-upload-dropzone ${draggingFile ? 'is-dragging' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDraggingFile(true);
          }}
          onDragLeave={() => setDraggingFile(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDraggingFile(false);
            const dropped = e.dataTransfer.files?.[0];
            if (dropped) setUploadFile(dropped);
          }}
        >
          <span className="field-label">
            3. 文献来源 ② · 本地拖入或上传 PDF / JATS XML 共享入库
          </span>
          <div className="row-wrap">
            <input
              type="file"
              accept=".pdf,.xml,.nxml"
              data-testid="lit-upload-file-input"
              onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
              style={{ flex: '1 1 180px', minWidth: 0 }}
            />
            <button
              type="button"
              data-testid="btn-lit-upload"
              disabled={uploading || !uploadFile}
              onClick={handleUploadLiterature}
            >
              {uploading ? '正在核验入库…' : '上传文献入库'}
            </button>
          </div>
          {uploadFeedback && (
            <div
              data-testid="lit-upload-feedback"
              className={`banner ${
                uploadFeedback.tone === 'success'
                  ? 'banner-success'
                  : uploadFeedback.tone === 'warning'
                    ? 'banner-warning'
                    : 'banner-error'
              }`}
            >
              <span className="wrap-anywhere">{uploadFeedback.message}</span>
            </div>
          )}
        </div>

        {/* Source Channel 3: Domain Registered Literature & Autonomous Skill Search */}
        <div className="subtle-region stack-sm">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <span className="field-label">
              4. 文献来源 ③ · 勾选本域已登记文献（已选 {selectedSourceIds.size} 篇）
            </span>
            {loadingLit && <span className="meta-text">加载中…</span>}
          </div>

          <label className="row-wrap" style={{ cursor: 'pointer' }}>
            <input
              type="checkbox"
              className="term-check-input"
              data-testid="chk-allow-auto-search"
              checked={allowAutoSearch}
              onChange={(e) => setAllowAutoSearch(e.target.checked)}
            />
            <span style={{ fontSize: '13px' }}>
              允许 FreeHand 按原版三套 Skill 自主检索并补拉白名单开放全文
            </span>
          </label>

          {domainLit.length > 5 && (
            <input
              type="search"
              value={litFilter}
              onChange={(e) => setLitFilter(e.target.value)}
              placeholder="按标题、编号或 DOI 筛选库内文献…"
            />
          )}

          <div className="lit-scroll-box" data-testid="domain-literature-list">
            {displayedDomainLit.length === 0 ? (
              <p className="meta-text">
                当前领域暂无可读已登记文献，可从上方上传 PDF/XML 或开启 Agent 自主搜网。
              </p>
            ) : (
              displayedDomainLit.map((entry) => {
                const checked = selectedSourceIds.has(entry.source_id);
                return (
                  <div
                    key={entry.source_id}
                    data-testid={`domain-lit-row-${entry.source_id}`}
                    className={`lit-candidate-item ${checked ? 'is-checked' : ''}`}
                  >
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <label
                        className="row-wrap"
                        style={{ flex: '1 1 180px', minWidth: 0, cursor: entry.readable ? 'pointer' : 'not-allowed' }}
                      >
                        <input
                          type="checkbox"
                          className="term-check-input"
                          data-testid={`chk-domain-lit-${entry.source_id}`}
                          disabled={!entry.readable}
                          checked={checked}
                          onChange={(e) => {
                            setSelectedSourceIds((prev) => {
                              const next = new Set(prev);
                              if (e.target.checked) next.add(entry.source_id);
                              else next.delete(entry.source_id);
                              return next;
                            });
                          }}
                        />
                        <strong className="wrap-anywhere" style={{ fontSize: '13px' }}>
                          {entry.title}
                        </strong>
                      </label>
                      <button
                        type="button"
                        data-testid={`btn-preview-domain-lit-${entry.source_id}`}
                        onClick={() =>
                          onOpenLiterature({
                            domainId: effectiveDomainId,
                            sourceId: entry.source_id,
                            fallbackTitle: entry.title,
                            fallbackDoi: entry.doi ?? null,
                          })
                        }
                      >
                        查阅原文
                      </button>
                    </div>
                    <div className="row-wrap meta-text">
                      <span className="code-id">{entry.source_id}</span>
                      <span className="tag">{entry.source_format}</span>
                      {entry.is_uploaded && <span className="tag tag-selected">网页上传</span>}
                      {!entry.readable && (
                        <span className="tag tag-warning">扫描件 unreadable_scan</span>
                      )}
                      {entry.doi && <span className="wrap-anywhere">DOI: {entry.doi}</span>}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {jobStartError && (
          <div className="banner banner-error" data-testid="extraction-start-error">
            <span className="wrap-anywhere">{jobStartError}</span>
          </div>
        )}

        {lockConflict && (
          <div
            className="banner banner-warning stack-sm"
            data-testid="extraction-lock-conflict-banner"
            role="alert"
          >
            <div className="stack-sm" style={{ width: '100%' }}>
              <strong>单实例抽取互斥锁占用（409 Conflict）</strong>
              <span className="wrap-anywhere">{lockConflict.message}</span>
              {lockConflict.runningJob && (
                <div className="subtle-region stack-sm">
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <span>
                      运行中任务：
                      <span className="code-id">{lockConflict.runningJob.job_id}</span>
                    </span>
                    <span className="tag tag-warning">
                      {lockConflict.runningJob.stage_label ||
                        lockConflict.runningJob.stage ||
                        '运行中'}
                    </span>
                  </div>
                  <span className="meta-text wrap-anywhere">
                    领域：{lockConflict.runningJob.domain_name || lockConflict.runningJob.domain_id} ·
                    议题：{lockConflict.runningJob.topic}
                  </span>
                  <div className="row-wrap">
                    <button
                      type="button"
                      onClick={async () => {
                        if (!lockConflict.runningJob?.job_id) return;
                        const j = await apiClient.getExtractionJob(
                          lockConflict.runningJob.job_id,
                        );
                        setActiveJob(j);
                      }}
                    >
                      查看运行中任务进度
                    </button>
                    <button
                      type="button"
                      className="btn-danger"
                      disabled={cancellingJob}
                      onClick={() => {
                        if (lockConflict.runningJob?.job_id) {
                          handleCancelJob(lockConflict.runningJob.job_id);
                        }
                      }}
                    >
                      取消该运行任务
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        <div className="row-wrap">
          <button
            type="button"
            className={hasReadyDraftToJump ? '' : 'btn-primary'}
            data-testid="btn-start-extraction"
            disabled={startingJob}
            onClick={handleStartExtraction}
          >
            {startingJob ? '正在申请互斥锁并启动…' : '启动建本体抽取'}
          </button>
          <span className="meta-text">
            Seatbelt 禁公网 · 仅开放本地白名单检索与复核桥 · 产物强制入待审草稿
          </span>
        </div>
      </aside>

      {/* Right Column: Live Job Progress, Audit Metrics, Jump to Draft & Recent Jobs */}
      <div className="extraction-progress-pane" aria-label="抽取任务进度与计量">
        {activeJob ? (
          <section
            className="flow-stage"
            data-testid="extraction-job-panel"
            aria-label="当前抽取任务状态"
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <div className="stack-sm" style={{ minWidth: 0 }}>
                <div className="row-wrap">
                  <strong style={{ fontSize: '15px' }}>
                    {activeJob.domain_name} ({activeJob.domain_id}) ·{' '}
                    {activeJob.mode === 'cold_start' ? '从零冷启动 V0.1' : '增量建本体抽取'}
                  </strong>
                  <span
                    data-testid="extraction-job-status-badge"
                    className={`tag ${
                      activeJob.status === 'succeeded'
                        ? 'tag-success'
                        : activeJob.status === 'failed'
                          ? 'tag-error'
                          : activeJob.status === 'cancelled'
                            ? 'tag-warning'
                            : 'tag-selected'
                    }`}
                  >
                    {JOB_STATUS_LABELS[activeJob.status] ?? activeJob.status}
                  </span>
                </div>
                <p className="meta-text wrap-anywhere">
                  任务 <span className="code-id">{activeJob.job_id}</span> · 基线{' '}
                  {activeJob.baseline_version} · 当前阶段：{activeJob.stage_label}
                </p>
                <p className="prose-measure wrap-anywhere">{activeJob.topic}</p>
              </div>

              {(activeJob.status === 'running' || activeJob.status === 'queued') && (
                <button
                  type="button"
                  className="btn-danger"
                  data-testid="btn-cancel-extraction"
                  disabled={cancellingJob}
                  onClick={() => handleCancelJob(activeJob.job_id)}
                >
                  {cancellingJob ? '正在取消…' : '取消抽取任务'}
                </button>
              )}
            </div>

            {/* 5-Stage Pipeline Strip */}
            <div className="extraction-stage-strip" aria-label="抽取五阶段进度">
              {PIPELINE_STAGES.map((st, idx) => {
                const stepNum = idx + 1;
                const isDone =
                  activeJob.status === 'succeeded' || currentStageIdx > stepNum;
                const isActive =
                  (activeJob.status === 'running' || activeJob.status === 'queued') &&
                  currentStageIdx === stepNum;
                return (
                  <div
                    key={st.id}
                    className={`extraction-stage-step ${
                      isDone ? 'is-done' : isActive ? 'is-active' : ''
                    }`}
                  >
                    <span>阶段 {stepNum}</span>
                    <strong>{st.label}</strong>
                  </div>
                );
              })}
            </div>

            {/* Live FreeHand Runtime Metrics */}
            <div
              className="extraction-metrics-bar"
              data-testid="extraction-job-metrics"
            >
              <div>
                <div className="meta-text">FreeHand 轮数 / bash</div>
                <strong>
                  {activeJob.metrics.turns} 轮 / {activeJob.metrics.bash_calls} 次
                </strong>
              </div>
              <div>
                <div className="meta-text">运行耗时</div>
                <strong>{activeJob.metrics.elapsed_sec.toFixed(1)} s</strong>
              </div>
              <div>
                <div className="meta-text">前缀缓存命中率</div>
                <strong>{activeJob.metrics.cache_hit_rate_pct.toFixed(1)}%</strong>
              </div>
              <div>
                <div className="meta-text">预估模型费用</div>
                <strong>${activeJob.metrics.cost_usd.toFixed(4)}</strong>
              </div>
              <div>
                <div className="meta-text">运行模型</div>
                <strong className="wrap-anywhere" style={{ fontSize: '12px' }}>
                  {activeJob.metrics.model || '准备中'}
                </strong>
              </div>
            </div>

            {activeJob.status === 'failed' && activeJob.error && (
              <div className="banner banner-error">
                <span className="wrap-anywhere">抽取失败：{activeJob.error}</span>
              </div>
            )}

            {activeJob.status === 'succeeded' && activeJob.draft_id && (
              <div
                className="banner banner-success"
                data-testid="extraction-succeeded-banner"
              >
                <div className="stack-sm">
                  <strong>
                    已生成待审草稿 {activeJob.draft_id}（新增 {activeJob.added_terms_count} 项词条，状态：待负责人批驳发版）
                  </strong>
                  <span className="meta-text">
                    已禁用自动发布；实际引用开放文献已归档入库，可在草稿页逐条勾选词项并查阅原文段落。
                  </span>
                </div>
                <button
                  type="button"
                  className="btn-primary"
                  data-testid="btn-jump-to-generated-draft"
                  onClick={() =>
                    onOpenGeneratedDraft({
                      domainId: activeJob.domain_id,
                      domainName: activeJob.domain_name,
                      headVersion: activeJob.baseline_version,
                      draftId: activeJob.draft_id!,
                    })
                  }
                >
                  查看并审阅待审草稿
                </button>
              </div>
            )}

            {/* Fetched Papers & Gate / G11 Review Rounds Summary */}
            {activeJob.fetched_papers.length > 0 && (
              <div className="stack-sm">
                <span className="field-label">
                  已拉取并校验开放获取全文 ({activeJob.fetched_papers.length})
                </span>
                {activeJob.fetched_papers.map((fp, idx) => (
                  <div
                    key={`${fp.source_id}-${idx}`}
                    className="subtle-region row-wrap"
                    style={{ justifyContent: 'space-between' }}
                  >
                    <div className="stack-sm" style={{ flex: '1 1 220px', minWidth: 0 }}>
                      <strong className="wrap-anywhere" style={{ fontSize: '13px' }}>
                        {fp.title || fp.source_id}
                      </strong>
                      <div className="row-wrap meta-text">
                        <span className="code-id">{fp.source_id}</span>
                        {fp.format && <span className="tag">{fp.format.toUpperCase()}</span>}
                        {fp.block_count != null && <span>{fp.block_count} 段</span>}
                        {fp.archived_to_domain && (
                          <span className="tag tag-success">已归档至本域文献库</span>
                        )}
                      </div>
                    </div>
                    {fp.archived_to_domain && (
                      <button
                        type="button"
                        onClick={() =>
                          onOpenLiterature({
                            domainId: activeJob.domain_id,
                            sourceId: fp.source_id,
                            fallbackTitle: fp.title ?? null,
                            fallbackDoi: fp.doi ?? null,
                          })
                        }
                      >
                        查原文
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}

            {activeJob.review_rounds.length > 0 && (
              <div className="stack-sm">
                <span className="field-label">
                  结构门禁与 G11 独立复核轨迹 ({activeJob.review_rounds.length} 轮)
                </span>
                {activeJob.review_rounds.map((rr) => (
                  <div key={rr.round} className="subtle-region stack-sm">
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <strong>
                        第 {rr.round} 轮 · 提交 {rr.added_count} 项新增概念
                      </strong>
                      <div className="row-wrap">
                        <span
                          className={`tag ${
                            rr.deterministic_passed ? 'tag-success' : 'tag-error'
                          }`}
                        >
                          {rr.deterministic_passed ? 'G01–G10 通过' : '门禁拦截'}
                        </span>
                        <span
                          className={`tag ${
                            rr.auto_review_approved ? 'tag-success' : 'tag-warning'
                          }`}
                        >
                          {rr.auto_review_approved
                            ? 'G11 复核收敛'
                            : `G11 建议返修 (${rr.issues_count})`}
                        </span>
                      </div>
                    </div>
                    {rr.reason && <p className="meta-text wrap-anywhere">{rr.reason}</p>}
                  </div>
                ))}
              </div>
            )}

            {activeJob.progress_logs.length > 0 && (
              <div className="stack-sm">
                <span className="field-label">实时执行日志</span>
                <div className="extraction-log-box">
                  {activeJob.progress_logs.map((line, idx) => (
                    <div key={idx} className="wrap-anywhere">
                      {line}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        ) : (
          <section className="flow-stage">
            <strong>在线建本体抽取执行器就绪</strong>
            <p className="meta-text prose-measure">
              请在左侧选择「已有领域增量抽取」或「新领域从零冷启动建本体」，配置议题与文献来源后点击「启动建本体抽取」。任务在严格禁公网的 Seatbelt 沙箱中串联原版三套建本体 Skill 执行，通过 G01–G10 逐字门禁与 G11 独立复核后自动生成待审草稿包。
            </p>
          </section>
        )}

        {/* Recent Extraction Jobs History */}
        <section className="flow-stage" aria-label="近期抽取任务记录">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <strong>近期抽取任务 ({recentJobs.length})</strong>
            <button type="button" onClick={refreshJobsList}>
              刷新任务列表
            </button>
          </div>
          {recentJobs.length === 0 ? (
            <p className="meta-text">暂无历史抽取任务记录。</p>
          ) : (
            <div className="stack-sm">
              {recentJobs.slice(0, 8).map((j) => {
                const isCurrent = activeJob?.job_id === j.job_id;
                return (
                  <button
                    key={j.job_id}
                    type="button"
                    data-testid={`extraction-job-item-${j.job_id}`}
                    className={`draft-list-item ${isCurrent ? 'is-selected' : ''}`}
                    onClick={() => setActiveJob(j)}
                  >
                    <div
                      className="row-wrap"
                      style={{ width: '100%', justifyContent: 'space-between' }}
                    >
                      <strong className="wrap-anywhere">
                        [{j.domain_name}] {j.topic}
                      </strong>
                      <span
                        className={`tag ${
                          j.status === 'succeeded'
                            ? 'tag-success'
                            : j.status === 'failed'
                              ? 'tag-error'
                              : j.status === 'cancelled'
                                ? 'tag-warning'
                                : 'tag-selected'
                        }`}
                      >
                        {JOB_STATUS_LABELS[j.status] ?? j.status}
                      </span>
                    </div>
                    <div className="row-wrap meta-text">
                      <span className="code-id">{j.job_id}</span>
                      <span>·</span>
                      <span>{j.mode === 'cold_start' ? '冷启动 V0.1' : `基线 ${j.baseline_version}`}</span>
                      <span>·</span>
                      <span>{j.metrics.turns} 轮 / {j.metrics.elapsed_sec.toFixed(1)}s</span>
                      {j.draft_id && (
                        <>
                          <span>·</span>
                          <span>草稿 {j.draft_id}</span>
                        </>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
