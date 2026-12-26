import React, { useEffect, useMemo, useState } from 'react';
import { apiClient } from '../api/client';
import { ChromeIconButton, SidebarLeftIcon } from './common/ChromeIconButtons';
import type {
  ChangeProposal,
  DraftDetailResponse,
  DraftSummary,
  LiteratureOpenRequest,
  OntologyBundle,
  PatchEntry,
  RebaseConflict,
  ReleaseResponse,
  ReleasesResponse,
} from '../types/ontology';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { DraftGateAndDiffSection } from './releases/DraftGateAndDiffSection';
import { ProposalDetailPanel } from './releases/ProposalDetailPanel';
import {
  DraftImportModal,
  ReleaseDecisionSection,
  ReleaseHistoryTimeline,
  type DependencyConflictState,
} from './releases/ReleaseDecisionAndModal';
import { ReleaseQueueSidebar } from './releases/ReleaseQueueSidebar';
import { LifecycleOverview } from './releases/LifecycleOverview';
import { parseDependencyConflictError } from './termHelpers';
import { formatDisplayVersion, formatVersionTitle } from '../utils/versionFormat';
import '../styles/release-center-clean.css';

const SAMPLE_SUBGRAPH_JSON = JSON.stringify(
  {
    upserts: {
      entity_types: [],
      relation_types: [],
      properties: [],
      parameter_catalog: [],
    },
    deprecate: [],
    explicit_deletes: [],
    sources: [],
  },
  null,
  2,
);

interface ReviewReleaseCenterProps {
  domainId: string;
  domainName: string;
  headVersion: string;
  selectedVersion: string;
  drafts: DraftSummary[];
  proposals: ChangeProposal[];
  releasesData: ReleasesResponse | null;
  loading?: boolean;
  selectedDraftId: string | null;
  onSelectDraftId: (draftId: string) => void;
  onLocateNode: (code: string) => void;
  onOpenQaPaths: () => void;
  onOpenAtlasDomain?: (domainId: string) => void;
  onPreviewDiffInAtlas?: (title: string, bundle: OntologyBundle, entries: PatchEntry[]) => void;
  onDraftImported: (detail: DraftDetailResponse) => Promise<void> | void;
  onDraftsChanged: () => Promise<void> | void;
  onReleaseSucceeded: (newVersion: string) => Promise<void> | void;
  externalDraftTarget?: {
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  } | null;
  onConsumeExternalDraftTarget?: () => void;
  onBackToBuilderSession?: (sessionId: string) => void;
  onOpenBuilderFromProposal?: (proposal: ChangeProposal) => void;
}

interface OverrideDomainContext {
  domainId: string;
  domainName: string;
  headVersion: string;
  drafts: DraftSummary[];
  proposals: ChangeProposal[];
  releasesData: ReleasesResponse | null;
  selectedDraftId: string | null;
}

export const ReviewReleaseCenter: React.FC<ReviewReleaseCenterProps> = ({
  domainId,
  domainName,
  headVersion,
  selectedVersion,
  drafts,
  proposals,
  releasesData,
  loading = false,
  selectedDraftId,
  onSelectDraftId,
  onLocateNode,
  onOpenQaPaths,
  onOpenAtlasDomain,
  onPreviewDiffInAtlas,
  onDraftImported,
  onDraftsChanged,
  onReleaseSucceeded,
  externalDraftTarget,
  onConsumeExternalDraftTarget,
  onBackToBuilderSession,
  onOpenBuilderFromProposal,
}) => {
  const [overrideCtx, setOverrideCtx] = useState<OverrideDomainContext | null>(null);
  const [litOpenReq, setLitOpenReq] = useState<LiteratureOpenRequest | null>(null);
  const [selectedProposalId, setSelectedProposalId] = useState<string | null>(null);
  const [proposalBusy, setProposalBusy] = useState(false);
  const [proposalActionError, setProposalActionError] = useState<string | null>(null);

  useEffect(() => {
    setOverrideCtx(null);
    setSelectedProposalId(null);
  }, [domainId]);

  const activeDomainId = overrideCtx ? overrideCtx.domainId : domainId;
  const activeDomainName = overrideCtx ? overrideCtx.domainName : domainName;
  const activeHeadVersion = overrideCtx ? overrideCtx.headVersion : headVersion;
  const activeDrafts = overrideCtx ? overrideCtx.drafts : drafts;
  const activeProposals = overrideCtx ? overrideCtx.proposals : proposals;
  const activeReleasesData = overrideCtx ? overrideCtx.releasesData : releasesData;
  const rawSelectedDraftId = overrideCtx ? overrideCtx.selectedDraftId : selectedDraftId;

  const effectiveDraftId = useMemo(() => {
    if (rawSelectedDraftId && activeDrafts.some((d) => d.draft_id === rawSelectedDraftId)) {
      return rawSelectedDraftId;
    }
    return activeDrafts[0]?.draft_id ?? null;
  }, [rawSelectedDraftId, activeDrafts]);

  const handleSelectActiveDraftId = (nextDraftId: string) => {
    setSelectedProposalId(null);
    setProposalActionError(null);
    if (overrideCtx) {
      setOverrideCtx({ ...overrideCtx, selectedDraftId: nextDraftId });
    } else {
      onSelectDraftId(nextDraftId);
    }
  };

  const selectedProposal = useMemo(
    () =>
      selectedProposalId
        ? activeProposals.find((p) => p.proposal_id === selectedProposalId) ?? null
        : null,
    [activeProposals, selectedProposalId],
  );

  const handleUpdateProposalStatus = async (
    proposalId: string,
    status: ChangeProposal['status'],
    reviewComment: string,
  ) => {
    setProposalBusy(true);
    setProposalActionError(null);
    try {
      await apiClient.updateProposal(activeDomainId, proposalId, {
        status,
        review_comment: reviewComment,
      });
      await refreshActiveCollections(activeDomainId);
    } catch (err) {
      setProposalActionError(err instanceof Error ? err.message : '更新提案状态失败');
    } finally {
      setProposalBusy(false);
    }
  };

  const refreshActiveCollections = async (targetDid: string, nextHeadVer?: string) => {
    if (!overrideCtx && targetDid === domainId) {
      await onDraftsChanged();
      return;
    }
    const [dRes, pRes, rRes] = await Promise.all([
      apiClient.getDrafts(targetDid),
      apiClient.getProposals(targetDid),
      apiClient.getReleases(targetDid),
    ]);
    setOverrideCtx((prev) =>
      prev && prev.domainId === targetDid
        ? {
            ...prev,
            headVersion: nextHeadVer ?? prev.headVersion,
            drafts: dRes.drafts ?? [],
            proposals: pRes.proposals ?? [],
            releasesData: rRes,
          }
        : prev,
    );
  };

  const [detail, setDetail] = useState<DraftDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [reviewComment, setReviewComment] = useState('');
  const [releaseVersion, setReleaseVersion] = useState('');
  const [releaseNotes, setReleaseNotes] = useState('');

  const [excludedCodes, setExcludedCodes] = useState<Set<string>>(new Set());
  const [dependencyConflict, setDependencyConflict] =
    useState<DependencyConflictState | null>(null);

  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [rebaseConflicts, setRebaseConflicts] = useState<RebaseConflict[]>([]);
  const [releaseSuccess, setReleaseSuccess] = useState<ReleaseResponse | null>(null);
  const [detailTab, setDetailTab] = useState<'diff' | 'graph' | 'source'>('diff');
  const [showQueueCol, setShowQueueCol] = useState(true);

  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importKind, setImportKind] = useState<'json' | 'archive'>('json');
  const [importTitle, setImportTitle] = useState('');
  const [importDesc, setImportDesc] = useState('');
  const [importLabel, setImportLabel] = useState('V0.2');
  const [importMode, setImportMode] = useState<'subgraph_upsert' | 'full_snapshot'>(
    'subgraph_upsert',
  );
  const [jsonText, setJsonText] = useState(SAMPLE_SUBGRAPH_JSON);
  const [archiveFile, setArchiveFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const fetchDetail = async (targetDid: string, draftId: string) => {
    setLoadingDetail(true);
    setDetailError(null);
    try {
      const res = await apiClient.getDraftDetail(targetDid, draftId);
      setDetail(res);
      setReleaseVersion((prev) => {
        if (res.recommended_versions && res.recommended_versions.length > 0) {
          return res.recommended_versions[0];
        }
        return prev;
      });
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : '加载草稿详情失败');
      setDetail(null);
    } finally {
      setLoadingDetail(false);
    }
  };

  useEffect(() => {
    setActionError(null);
    setDependencyConflict(null);
    setExcludedCodes(new Set());
    setRebaseConflicts([]);
    setReleaseSuccess(null);
    setReviewComment('');
    setReleaseNotes('');
    setDetailTab('diff');
    if (!effectiveDraftId || !activeDomainId) {
      setDetail(null);
      return;
    }
    void fetchDetail(activeDomainId, effectiveDraftId);
  }, [activeDomainId, effectiveDraftId]);

  useEffect(() => {
    if (!externalDraftTarget) return;
    const target = externalDraftTarget;
    onConsumeExternalDraftTarget?.();
    if (target.domainId === domainId) {
      setOverrideCtx(null);
      void Promise.resolve(onDraftsChanged()).then(() => {
        onSelectDraftId(target.draftId);
      });
      return;
    }
    Promise.all([
      apiClient.getDrafts(target.domainId),
      apiClient.getProposals(target.domainId),
      apiClient.getReleases(target.domainId),
    ])
      .then(([dRes, pRes, rRes]) => {
        setOverrideCtx({
          domainId: target.domainId,
          domainName: target.domainName,
          headVersion: target.headVersion,
          drafts: dRes.drafts ?? [],
          proposals: pRes.proposals ?? [],
          releasesData: rRes,
          selectedDraftId: target.draftId,
        });
      })
      .catch(() => {
        // Resilient fallback
      });
  }, [
    externalDraftTarget,
    domainId,
    onConsumeExternalDraftTarget,
    onDraftsChanged,
    onSelectDraftId,
  ]);

  const handleImportJson = async (e: React.FormEvent) => {
    e.preventDefault();
    setImportError(null);
    setImporting(true);
    try {
      const parsed = JSON.parse(jsonText) as Record<string, unknown>;
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('导入的 JSON 必须是对象结构。');
      }
      const rawUpserts =
        parsed.upserts && typeof parsed.upserts === 'object'
          ? (parsed.upserts as Record<string, Array<Record<string, unknown>>>)
          : {
              entity_types: Array.isArray(parsed.entity_types)
                ? (parsed.entity_types as Array<Record<string, unknown>>)
                : [],
              relation_types: Array.isArray(parsed.relation_types)
                ? (parsed.relation_types as Array<Record<string, unknown>>)
                : [],
              properties: Array.isArray(parsed.properties)
                ? (parsed.properties as Array<Record<string, unknown>>)
                : [],
              parameter_catalog: Array.isArray(parsed.parameter_catalog)
                ? (parsed.parameter_catalog as Array<Record<string, unknown>>)
                : [],
            };

      const resolvedTitle =
        importTitle.trim() ||
        (typeof parsed.title === 'string' && parsed.title.trim()) ||
        `${activeDomainName} 议题草稿 (${importMode})`;
      const resolvedDesc =
        importDesc.trim() ||
        (typeof parsed.topic_description === 'string' ? parsed.topic_description : '');
      const resolvedBaseline =
        (typeof parsed.baseline_version === 'string' && parsed.baseline_version.trim()) ||
        activeHeadVersion ||
        selectedVersion;
      const resolvedLabel =
        importLabel.trim() ||
        (typeof parsed.draft_label === 'string' && parsed.draft_label.trim()) ||
        'V0.2';

      const importedDetail = await apiClient.importDraftJson(activeDomainId, {
        draft_id:
          typeof parsed.draft_id === 'string' && parsed.draft_id.trim()
            ? parsed.draft_id.trim()
            : undefined,
        title: resolvedTitle,
        topic_description: resolvedDesc,
        baseline_version: resolvedBaseline,
        draft_label: resolvedLabel,
        import_mode: importMode,
        upserts: rawUpserts,
        deprecate: Array.isArray(parsed.deprecate)
          ? (parsed.deprecate as Array<Record<string, string | null>>)
          : [],
        explicit_deletes: Array.isArray(parsed.explicit_deletes)
          ? (parsed.explicit_deletes as string[])
          : [],
        sources: Array.isArray(parsed.sources)
          ? (parsed.sources as Array<Record<string, unknown>>)
          : [],
        domain_rules: typeof parsed.domain_rules === 'string' ? parsed.domain_rules : null,
      });

      setImportModalOpen(false);
      if (overrideCtx) {
        await refreshActiveCollections(activeDomainId);
        handleSelectActiveDraftId(importedDetail.draft.draft_id);
      } else {
        await onDraftImported(importedDetail);
      }
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入 JSON 草稿失败');
    } finally {
      setImporting(false);
    }
  };

  const handleImportArchive = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!archiveFile) {
      setImportError('请先选择导出包 ZIP 或 JSON 文件。');
      return;
    }
    setImportError(null);
    setImporting(true);
    try {
      const formData = new FormData();
      formData.append('file', archiveFile);
      formData.append('title', importTitle.trim() || archiveFile.name);
      formData.append('import_mode', importMode);
      formData.append('baseline_version', activeHeadVersion || selectedVersion);

      const importedDetail = await apiClient.importDraftArchive(activeDomainId, formData);
      setArchiveFile(null);
      setImportModalOpen(false);
      if (overrideCtx) {
        await refreshActiveCollections(activeDomainId);
        handleSelectActiveDraftId(importedDetail.draft.draft_id);
      } else {
        await onDraftImported(importedDetail);
      }
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入归档包失败');
    } finally {
      setImporting(false);
    }
  };

  const handleRebase = async () => {
    if (!effectiveDraftId) return;
    setActionBusy('rebase');
    setActionError(null);
    setRebaseConflicts([]);
    try {
      const res = await apiClient.rebaseDraft(activeDomainId, effectiveDraftId);
      if (!res.success && res.conflicts && res.conflicts.length > 0) {
        setRebaseConflicts(res.conflicts);
        setActionError('自动变基检测到编码字段碰撞，请先解决冲突或调整草稿。');
      } else {
        await refreshActiveCollections(activeDomainId);
        await fetchDetail(activeDomainId, effectiveDraftId);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '自动变基失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleReject = async () => {
    if (!effectiveDraftId) return;
    if (!reviewComment.trim()) {
      setActionError('驳回或批准发版前必须填写审阅意见。');
      return;
    }
    setActionBusy('reject');
    setActionError(null);
    try {
      await apiClient.rejectDraft(activeDomainId, effectiveDraftId, reviewComment.trim());
      await refreshActiveCollections(activeDomainId);
      await fetchDetail(activeDomainId, effectiveDraftId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '驳回草稿失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleApproveRelease = async () => {
    if (!effectiveDraftId) return;
    if (!reviewComment.trim()) {
      setActionError('批准并发版前必须填写审阅意见。');
      return;
    }
    if (!releaseVersion.trim()) {
      setActionError('请填写或选择新正式版本号。');
      return;
    }
    setActionBusy('release');
    setActionError(null);
    setDependencyConflict(null);
    setReleaseSuccess(null);
    try {
      const combinedNotes = releaseNotes.trim()
        ? `${reviewComment.trim()}；${releaseNotes.trim()}`
        : reviewComment.trim();
      const res = await apiClient.releaseDraft(activeDomainId, effectiveDraftId, {
        new_version: releaseVersion.trim(),
        release_notes: combinedNotes,
        excluded_codes: Array.from(excludedCodes),
      });
      setReleaseSuccess(res);
      if (overrideCtx) {
        await refreshActiveCollections(activeDomainId, res.version);
        await onReleaseSucceeded(headVersion);
      } else {
        await onReleaseSucceeded(res.version);
      }
      await fetchDetail(activeDomainId, effectiveDraftId);
    } catch (err) {
      const conflict = parseDependencyConflictError(err, Array.from(excludedCodes));
      if (conflict) {
        setDependencyConflict(conflict);
        return;
      }
      setActionError(err instanceof Error ? err.message : '批准并发版失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleDeprecationDecisions = async (
    decisions: Record<string, 'deprecate' | 'retain'>,
  ) => {
    if (!effectiveDraftId) return;
    setActionBusy('deprecations');
    setActionError(null);
    try {
      const updatedDetail = await apiClient.updateDraftDeprecations(
        activeDomainId,
        effectiveDraftId,
        decisions,
      );
      setDetail(updatedDetail);
      await refreshActiveCollections(activeDomainId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新整包废弃核准失败');
    } finally {
      setActionBusy(null);
    }
  };

  const isReleasedOrRejected =
    detail?.draft.status === 'approved_released' ||
    detail?.draft.status === 'rejected';
  const addedEntries = useMemo(
    () => (detail?.patch.entries ?? []).filter((e) => e.op === 'add'),
    [detail],
  );
  const selectedAddedCount = Math.max(0, addedEntries.length - excludedCodes.size);
  const hasAllAddedExcluded =
    addedEntries.length > 0 &&
    selectedAddedCount === 0 &&
    (detail?.patch.entries.length ?? 0) === addedEntries.length;

  const hasComment = reviewComment.trim().length > 0;
  const canRelease =
    Boolean(detail) &&
    detail!.gate_report.passed &&
    !detail!.is_stale_baseline &&
    !isReleasedOrRejected &&
    !hasAllAddedExcluded &&
    releaseVersion.trim().length > 0 &&
    hasComment;

  const activeStepPrimary: 'modal' | 'rebase' | 'release' | 'import' = importModalOpen
    ? 'modal'
    : detail && !isReleasedOrRejected && detail.is_stale_baseline
      ? 'rebase'
      : detail && !isReleasedOrRejected && detail.gate_report.passed
        ? 'release'
        : 'import';

  const textSamples = detail?.draft?.text_samples ?? [];
  const changeCounts = useMemo(() => {
    const entries = detail?.patch.entries ?? [];
    return {
      added: entries.filter((entry) => entry.op === 'add').length,
      modified: entries.filter((entry) => entry.op === 'modify').length,
      removed: entries.filter((entry) => entry.op === 'delete' || entry.op === 'deprecate').length,
    };
  }, [detail]);
  const autoReviewReport =
    detail?.draft?.auto_review ?? detail?.draft?.modeling_notes?.auto_review ?? null;
  const openQuestions = useMemo(() => {
    const raw = detail?.draft?.modeling_notes?.open_questions;
    return Array.isArray(raw)
      ? raw.filter((q): q is string => typeof q === 'string' && Boolean(q.trim()))
      : [];
  }, [detail]);

  return (
    <section className="page-surface" aria-label="变更与发版">
      <div className="surface-toolbar">
        <div className="release-toolbar-left">
          <ChromeIconButton
            data-testid="btn-toggle-release-queue"
            active={showQueueCol}
            aria-expanded={showQueueCol}
            label={showQueueCol ? '收起待处理队列' : '展开待处理队列'}
            icon={<SidebarLeftIcon open={showQueueCol} />}
            onClick={() => setShowQueueCol((prev) => !prev)}
          />
          <div>
            <h2 className="release-page-title">
              {activeDomainName} · 变更与发版
            </h2>
            <p className="release-page-subtitle">审阅待发布变更，确认无误后发布新版本</p>
          </div>
        </div>

        <div className="row-wrap">
          {overrideCtx && (
            <button type="button" onClick={() => setOverrideCtx(null)}>
              返回顶栏当前域 ({domainName})
            </button>
          )}
          <span className="tag" title={formatVersionTitle(activeHeadVersion)}>
            当前 HEAD：{formatDisplayVersion(activeHeadVersion)}
          </span>
        </div>
      </div>

      <LifecycleOverview onOpenAtlasDomain={onOpenAtlasDomain} />

      <div className={`releases-layout release-center-layout ${showQueueCol ? '' : 'no-queue'}`}>
        {showQueueCol && (
          <ReleaseQueueSidebar
            activeDrafts={activeDrafts}
            activeProposals={activeProposals}
            activeHeadVersion={activeHeadVersion}
            effectiveDraftId={effectiveDraftId}
            selectedProposalId={selectedProposal?.proposal_id ?? null}
            isImportPrimary={activeStepPrimary === 'import'}
            loading={!overrideCtx && loading}
            onOpenImportModal={() => {
              setImportError(null);
              setImportModalOpen(true);
            }}
            onSelectDraftId={handleSelectActiveDraftId}
            onSelectProposalId={(propId) => {
              setSelectedProposalId(propId);
              setProposalActionError(null);
            }}
          />
        )}

        <div className="releases-flow-pane">
          {selectedProposal ? (
            <ProposalDetailPanel
              proposal={selectedProposal}
              activeHeadVersion={activeHeadVersion}
              busy={proposalBusy}
              errorMsg={proposalActionError}
              onUpdateStatus={(pid, st, cmt) => void handleUpdateProposalStatus(pid, st, cmt)}
              onLocateNode={onLocateNode}
              onOpenBuilderFromProposal={onOpenBuilderFromProposal}
            />
          ) : (loading && !overrideCtx && activeDrafts.length === 0) || (loadingDetail && !detail) ? (
            <p className="meta-text">正在加载变更与草稿详情…</p>
          ) : detailError ? (
            <div className="banner banner-error">
              <span>{detailError}</span>
            </div>
          ) : detail ? (
            <>
              <section className="release-summary-card" aria-label="变更摘要">
                <div className="release-summary-copy">
                  <span className="release-eyebrow">待审变更</span>
                  <h3>{detail.draft.title}</h3>
                  <p>{detail.draft.topic_description || '这份草稿准备将一组词项变更加入知识图谱。'}</p>
                </div>
                <div className="release-summary-stats" aria-label="变更统计">
                  <div><strong>{changeCounts.added}</strong><span>新增</span></div>
                  <div><strong>{changeCounts.modified}</strong><span>修改</span></div>
                  <div><strong>{changeCounts.removed}</strong><span>删除 / 废弃</span></div>
                </div>
                <div className="release-summary-check">
                  <span className={`release-status-dot ${detail.gate_report.passed ? 'is-ok' : 'is-bad'}`} />
                  <div><strong>{detail.gate_report.passed ? '结构检查已通过' : '结构检查需要处理'}</strong><span>{detail.gate_report.passed ? '可以继续审阅并准备发版' : `${detail.gate_report.error_count} 项错误需要先处理`}</span></div>
                </div>
              </section>

              <div className="release-detail-tabs" role="tablist" aria-label="变更详情">
                <button type="button" role="tab" aria-selected={detailTab === 'diff'} className={detailTab === 'diff' ? 'is-active' : ''} onClick={() => setDetailTab('diff')}>改动明细 <span>{detail.patch.entries.length}</span></button>
                <button type="button" role="tab" aria-selected={detailTab === 'graph'} className={detailTab === 'graph' ? 'is-active' : ''} onClick={() => setDetailTab('graph')}>图谱预览</button>
                <button type="button" role="tab" aria-selected={detailTab === 'source'} className={detailTab === 'source' ? 'is-active' : ''} onClick={() => setDetailTab('source')}>来源与门禁详情</button>
              </div>

              <div className={`release-detail-panel release-detail-panel-${detailTab}`}>
                <DraftGateAndDiffSection
                  detail={detail}
                  domainId={domainId}
                  activeDomainId={activeDomainId}
                  activeHeadVersion={activeHeadVersion}
                  actionBusy={actionBusy}
                  isReleasedOrRejected={isReleasedOrRejected}
                  isRebasePrimary={activeStepPrimary === 'rebase'}
                  rebaseConflicts={rebaseConflicts}
                  textSamples={textSamples}
                  autoReviewReport={autoReviewReport}
                  openQuestions={openQuestions}
                  addedEntries={addedEntries}
                  selectedAddedCount={selectedAddedCount}
                  excludedCodes={excludedCodes}
                  onToggleTermChecked={(code, checked) => {
                  setDependencyConflict(null);
                  setExcludedCodes((prev) => {
                    const next = new Set(prev);
                    if (checked) next.delete(code);
                    else next.add(code);
                    return next;
                  });
                  }}
                  onSelectAllAddedTerms={() => {
                  setExcludedCodes(new Set());
                  setDependencyConflict(null);
                }}
                  onRebase={() => void handleRebase()}
                  onDeprecationDecisions={(decisions) =>
                  void handleDeprecationDecisions(decisions)
                }
                  onOpenQaPaths={onOpenQaPaths}
                  onPreviewDiffInAtlas={onPreviewDiffInAtlas}
                  onBackToBuilderSession={onBackToBuilderSession}
                  onOpenLiterature={setLitOpenReq}
                />
              </div>

              <ReleaseDecisionSection
                detail={detail}
                activeDomainId={activeDomainId}
                status={{
                  actionBusy,
                  actionError,
                  dependencyConflict,
                  releaseSuccess,
                  isReleasedOrRejected,
                  isReleasePrimary: activeStepPrimary === 'release',
                  canRelease,
                  hasComment,
                  hasAllAddedExcluded,
                  excludedCount: excludedCodes.size,
                  selectedAddedCount,
                  totalAddedCount: addedEntries.length,
                }}
                form={{
                  reviewComment,
                  releaseVersion,
                  releaseNotes,
                  onChangeReviewComment: setReviewComment,
                  onChangeReleaseVersion: setReleaseVersion,
                  onChangeReleaseNotes: setReleaseNotes,
                }}
                actions={{
                  onCascadeExcludeDependents: (affectedCodes) => {
                    setExcludedCodes((prev) => {
                      const next = new Set(prev);
                      for (const c of affectedCodes) {
                        if (addedEntries.some((ae) => ae.code === c)) {
                          next.add(c);
                        }
                      }
                      return next;
                    });
                    setDependencyConflict(null);
                  },
                  onResetAllExclusions: () => {
                    setExcludedCodes(new Set());
                    setDependencyConflict(null);
                  },
                  onReject: () => void handleReject(),
                  onApproveRelease: () => void handleApproveRelease(),
                }}
              />
            </>
          ) : (
            <p className="meta-text">请在左侧队列选择草稿，或点击「导入草稿」。</p>
          )}

          <ReleaseHistoryTimeline releasesData={activeReleasesData} />
        </div>
      </div>

      <LiteratureReaderDrawer
        request={litOpenReq}
        domainDisplayName={activeDomainName}
        onClose={() => setLitOpenReq(null)}
      />

      <DraftImportModal
        open={importModalOpen}
        activeHeadVersion={activeHeadVersion}
        importKind={importKind}
        importMode={importMode}
        importTitle={importTitle}
        importDesc={importDesc}
        importLabel={importLabel}
        jsonText={jsonText}
        importing={importing}
        importError={importError}
        onClose={() => {
          setImportError(null);
          setImportModalOpen(false);
        }}
        onChangeImportKind={(kind) => {
          setImportError(null);
          setImportKind(kind);
        }}
        onChangeImportMode={setImportMode}
        onChangeImportTitle={setImportTitle}
        onChangeImportDesc={setImportDesc}
        onChangeImportLabel={setImportLabel}
        onChangeJsonText={setJsonText}
        onChangeArchiveFile={setArchiveFile}
        onSubmitJson={handleImportJson}
        onSubmitArchive={handleImportArchive}
      />
    </section>
  );
};
