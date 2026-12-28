import React, { useEffect, useMemo, useState } from 'react';
import { apiClient } from '../api/client';
import { AtlasSelect } from './common/AtlasSelect';
import { ChromeIconButton, SidebarLeftIcon } from './common/ChromeIconButtons';
import {
  ATLAS_V1_MODULES,
  type AtlasModuleFilterId,
  type ChangeProposal,
  type DraftDetailResponse,
  type DraftSummary,
  type LiteratureOpenRequest,
  type OntologyBundle,
  type PatchEntry,
  type RebaseConflict,
  type ReleaseResponse,
  type ReleasesResponse,
} from '../types/ontology';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { DraftGateAndDiffSection } from './releases/DraftGateAndDiffSection';
import { DraftModuleReviewPanel } from './releases/DraftModuleReviewPanel';
import { ProposalDetailPanel } from './releases/ProposalDetailPanel';
import {
  DraftImportModal,
  ReleaseDecisionSection,
  ReleaseHistoryTimeline,
  type DependencyConflictState,
} from './releases/ReleaseDecisionAndModal';
import { ReleaseQueueSidebar } from './releases/ReleaseQueueSidebar';
import { LifecycleOverview } from './releases/LifecycleOverview';
import { useReleaseCenterActions } from './releases/useReleaseCenterActions';
import { formatDisplayVersion, formatVersionTitle } from '../utils/versionFormat';
import { stripModulePrefix } from './termHelpers';
import '../styles/release-center-clean.css';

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
  const [moduleFilter, setModuleFilter] = useState<AtlasModuleFilterId>('all');

  useEffect(() => {
    setOverrideCtx(null);
    setSelectedProposalId(null);
    setModuleFilter('all');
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
    setModuleFilter('all');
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

  const handleUpdateProposalStatus = async (
    proposalId: string,
    status: ChangeProposal['status'],
    reviewCommentText: string,
  ) => {
    setProposalBusy(true);
    setProposalActionError(null);
    try {
      await apiClient.updateProposal(activeDomainId, proposalId, {
        status,
        review_comment: reviewCommentText,
      });
      await refreshActiveCollections(activeDomainId);
    } catch (err) {
      setProposalActionError(err instanceof Error ? err.message : '更新提案状态失败');
    } finally {
      setProposalBusy(false);
    }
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

  const fetchDetail = async (targetDid: string, draftId: string) => {
    setLoadingDetail(true);
    setDetailError(null);
    try {
      const res = await apiClient.getDraftDetail(targetDid, draftId);
      setDetail(res);
      setReleaseVersion((prev) =>
        res.recommended_versions && res.recommended_versions.length > 0
          ? res.recommended_versions[0]
          : prev,
      );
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
    setModuleFilter('all');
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
      .catch(() => undefined);
  }, [
    externalDraftTarget,
    domainId,
    onConsumeExternalDraftTarget,
    onDraftsChanged,
    onSelectDraftId,
  ]);

  const actions = useReleaseCenterActions({
    domainId,
    activeDomainId,
    activeDomainName,
    activeHeadVersion,
    headVersion,
    selectedVersion,
    effectiveDraftId,
    hasOverrideCtx: Boolean(overrideCtx),
    excludedCodes,
    reviewComment,
    releaseVersion,
    releaseNotes,
    setDetail,
    setActionBusy,
    setActionError,
    setDependencyConflict,
    setRebaseConflicts,
    setReleaseSuccess,
    refreshActiveCollections,
    fetchDetail,
    handleSelectActiveDraftId,
    onDraftImported,
    onReleaseSucceeded,
  });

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

  const activeStepPrimary: 'modal' | 'rebase' | 'release' | 'import' = actions.importModalOpen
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

  const moduleSelectOptions = useMemo(() => {
    const summaryByMod = new Map((detail?.module_summary ?? []).map((m) => [m.module_id, m]));
    return [
      { value: 'all', label: '全部模块分区' },
      ...ATLAS_V1_MODULES.map((m) => {
        const s = summaryByMod.get(m.id);
        const suffix = s && s.touched_count > 0 ? ` (+${s.touched_count})` : '';
        return { value: m.id, label: `${m.name}${suffix}` };
      }),
    ];
  }, [detail?.module_summary]);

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
            <h2 className="release-page-title">{activeDomainName} · 变更与发版</h2>
            <p className="release-page-subtitle">
              同一材料统一大图下支持按模块分区专家审定，确认无误后汇总发布新版本
            </p>
          </div>
        </div>

        <div className="release-module-filter-bar">
          <AtlasSelect
            size="sm"
            ariaLabel="按模块分区筛选审定范围"
            testId="release-module-filter-select"
            value={moduleFilter}
            options={moduleSelectOptions}
            onChange={(val) => setModuleFilter(val as AtlasModuleFilterId)}
          />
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
              actions.setImportError(null);
              actions.setImportModalOpen(true);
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
                  <h3>{stripModulePrefix(detail.draft.title) || detail.draft.title}</h3>
                  <p>
                    {stripModulePrefix(detail.draft.topic_description) ||
                      '这份草稿准备将一组词项变更融合进该材料统一知识图谱。'}
                  </p>
                </div>
                <div className="release-summary-stats" aria-label="变更统计">
                  <div><strong>{changeCounts.added}</strong><span>新增</span></div>
                  <div><strong>{changeCounts.modified}</strong><span>修改</span></div>
                  <div><strong>{changeCounts.removed}</strong><span>删除 / 废弃</span></div>
                </div>
                <div className="release-summary-check">
                  <span className={`release-status-dot ${detail.gate_report.passed ? 'is-ok' : 'is-bad'}`} />
                  <div>
                    <strong>{detail.gate_report.passed ? '结构检查已通过' : '结构检查需要处理'}</strong>
                    <span>
                      {detail.gate_report.passed
                        ? '可以继续按模块分区审定并准备发版'
                        : `${detail.gate_report.error_count} 项错误需要先处理`}
                    </span>
                  </div>
                </div>
              </section>

              <DraftModuleReviewPanel
                moduleSummary={detail.module_summary ?? []}
                selectedModuleFilter={moduleFilter}
                isReleasedOrRejected={isReleasedOrRejected}
                actionBusy={actionBusy}
                onSelectModuleFilter={setModuleFilter}
                onUpdateModuleReview={(mid, st) => void actions.handleUpdateModuleReview(mid, st)}
              />

              <div className="release-detail-tabs" role="tablist" aria-label="变更详情">
                <button type="button" role="tab" aria-selected={detailTab === 'diff'} className={detailTab === 'diff' ? 'is-active' : ''} onClick={() => setDetailTab('diff')}>
                  改动明细 <span>{detail.patch.entries.length}</span>
                </button>
                <button type="button" role="tab" aria-selected={detailTab === 'graph'} className={detailTab === 'graph' ? 'is-active' : ''} onClick={() => setDetailTab('graph')}>
                  图谱预览
                </button>
                <button type="button" role="tab" aria-selected={detailTab === 'source'} className={detailTab === 'source' ? 'is-active' : ''} onClick={() => setDetailTab('source')}>
                  来源与门禁详情
                </button>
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
                  moduleFilter={moduleFilter}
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
                  onRebase={() => void actions.handleRebase()}
                  onDeprecationDecisions={(decisions) =>
                    void actions.handleDeprecationDecisions(decisions)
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
                  onReject: () => void actions.handleReject(),
                  onApproveRelease: () => void actions.handleApproveRelease(),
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
        open={actions.importModalOpen}
        activeHeadVersion={activeHeadVersion}
        importKind={actions.importKind}
        importMode={actions.importMode}
        importTitle={actions.importTitle}
        importDesc={actions.importDesc}
        importLabel={actions.importLabel}
        jsonText={actions.jsonText}
        importing={actions.importing}
        importError={actions.importError}
        onClose={() => {
          actions.setImportError(null);
          actions.setImportModalOpen(false);
        }}
        onChangeImportKind={(kind) => {
          actions.setImportError(null);
          actions.setImportKind(kind);
        }}
        onChangeImportMode={actions.setImportMode}
        onChangeImportTitle={actions.setImportTitle}
        onChangeImportDesc={actions.setImportDesc}
        onChangeImportLabel={actions.setImportLabel}
        onChangeJsonText={actions.setJsonText}
        onChangeArchiveFile={actions.setArchiveFile}
        onSubmitJson={actions.handleImportJson}
        onSubmitArchive={actions.handleImportArchive}
      />
    </section>
  );
};
