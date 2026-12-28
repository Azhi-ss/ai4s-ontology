import React from 'react';
import {
  ATLAS_V1_MODULES,
  type ChangeProposal,
  type DraftSummary,
} from '../../types/ontology';
import { DRAFT_STATUS_LABELS, SOURCE_MODE_LABELS, stripModulePrefix } from '../termHelpers';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';
import { getProposalStatusTone, PROPOSAL_STATUS_LABELS } from './ProposalDetailPanel';

interface ReleaseQueueSidebarProps {
  activeDrafts: DraftSummary[];
  activeProposals: ChangeProposal[];
  activeHeadVersion: string;
  effectiveDraftId: string | null;
  selectedProposalId: string | null;
  isImportPrimary: boolean;
  loading?: boolean;
  onOpenImportModal: () => void;
  onSelectDraftId: (draftId: string) => void;
  onSelectProposalId: (proposalId: string) => void;
}

const isPendingDraft = (d: DraftSummary) =>
  d.status === 'draft_for_audit' || d.status === 'needs_rebase';
const isPendingProposal = (p: ChangeProposal) =>
  p.status === 'open' || p.status === 'linked_draft';

export const ReleaseQueueSidebar: React.FC<ReleaseQueueSidebarProps> = ({
  activeDrafts,
  activeProposals,
  activeHeadVersion,
  effectiveDraftId,
  selectedProposalId,
  isImportPrimary,
  loading = false,
  onOpenImportModal,
  onSelectDraftId,
  onSelectProposalId,
}) => {
  const pendingDrafts = activeDrafts.filter(isPendingDraft);
  const terminalDrafts = activeDrafts.filter((d) => !isPendingDraft(d));
  const pendingProposals = activeProposals.filter(isPendingProposal);
  const terminalProposals = activeProposals.filter((p) => !isPendingProposal(p));

  const pendingCount = pendingDrafts.length + pendingProposals.length;
  const terminalCount = terminalDrafts.length + terminalProposals.length;
  const terminalSelected =
    (selectedProposalId != null &&
      terminalProposals.some((p) => p.proposal_id === selectedProposalId)) ||
    (selectedProposalId == null &&
      effectiveDraftId != null &&
      terminalDrafts.some((d) => d.draft_id === effectiveDraftId));

  const renderDraftItem = (d: DraftSummary) => {
    const isSelected = selectedProposalId === null && d.draft_id === effectiveDraftId;
    const statusTone =
      d.status === 'approved_released'
        ? 'tag-success'
        : d.status === 'rejected'
          ? 'tag-error'
          : d.status === 'needs_rebase'
            ? 'tag-warning'
            : '';
    return (
      <button
        key={d.draft_id}
        type="button"
        data-testid={`draft-list-item-${d.draft_id}`}
        className={`draft-list-item ${isSelected ? 'is-selected' : ''}`}
        onClick={() => onSelectDraftId(d.draft_id)}
      >
        <div
          className="row-wrap"
          style={{ width: '100%', justifyContent: 'space-between' }}
        >
          <strong className="wrap-anywhere">
            {stripModulePrefix(d.title) || d.title}
          </strong>
          <span className={`tag ${statusTone}`}>
            {DRAFT_STATUS_LABELS[d.status] ?? d.status}
          </span>
        </div>
        <div className="row-wrap meta-text">
          <span>{SOURCE_MODE_LABELS[d.generation_mode] ?? d.generation_mode}</span>
          <span>·</span>
          <span title={formatVersionTitle(d.baseline_version)}>
            基线 {formatDisplayVersion(d.baseline_version)}
          </span>
          <span>·</span>
          <span>{d.draft_label}</span>
        </div>
      </button>
    );
  };

  const renderProposalItem = (prop: ChangeProposal) => {
    const isSelected = selectedProposalId === prop.proposal_id;
    return (
      <button
        key={prop.proposal_id}
        type="button"
        className={`proposal-queue-item ${isSelected ? 'is-selected' : ''}`}
        data-testid={`proposal-list-item-${prop.proposal_id}`}
        onClick={() => onSelectProposalId(prop.proposal_id)}
      >
        <div
          className="row-wrap"
          style={{ width: '100%', justifyContent: 'space-between' }}
        >
          <strong className="wrap-anywhere">
            {stripModulePrefix(prop.title) || prop.title}
          </strong>
          <span className={`tag ${getProposalStatusTone(prop.status)}`}>
            {PROPOSAL_STATUS_LABELS[prop.status] ?? prop.status}
          </span>
        </div>
        <div className="row-wrap meta-text">
          <span>{prop.gap_id ? `缺口 ${prop.gap_id}` : '节点提改'}</span>
          {prop.module_id && (
            <>
              <span>·</span>
              <span>
                {prop.module_id
                  ? ATLAS_V1_MODULES.find((mod) => mod.id === prop.module_id)?.name || '所属模块'
                  : ''}
              </span>
            </>
          )}
          <span>·</span>
          <span title={formatVersionTitle(prop.baseline_version || activeHeadVersion)}>
            基线 {formatDisplayVersion(prop.baseline_version || activeHeadVersion)}
          </span>
        </div>
      </button>
    );
  };

  const isInitialLoading =
    loading && activeDrafts.length === 0 && activeProposals.length === 0;

  return (
    <aside className="releases-queue-pane" aria-label="待处理队列">
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <strong data-testid="release-pending-queue-title">
          {isInitialLoading ? '待处理队列' : `待处理队列 (${pendingCount})`}
        </strong>
        <button
          type="button"
          className={isImportPrimary ? 'btn-primary' : ''}
          data-testid="btn-open-import-modal"
          onClick={onOpenImportModal}
        >
          导入草稿
        </button>
      </div>

      {isInitialLoading ? (
        <p className="meta-text" data-testid="release-queue-loading" role="status">
          正在加载待处理草稿与提案队列…
        </p>
      ) : (
        <>
          <div className="queue-list">
            <span className="field-label">议题与草稿 ({pendingDrafts.length})</span>
            {pendingDrafts.length === 0 ? (
              <p className="meta-text">
                暂无待审草稿，可点击上方「导入草稿」，或前往「智能体 · 建本体」提交草稿。
              </p>
            ) : (
              pendingDrafts.map(renderDraftItem)
            )}
          </div>

          <div className="queue-list" data-testid="proposal-list">
            <span className="field-label">变更提案 ({pendingProposals.length})</span>
            {pendingProposals.length === 0 ? (
              <p className="meta-text">暂无待处理提案，可从图谱节点或事实缺口抽屉发起。</p>
            ) : (
              pendingProposals.map(renderProposalItem)
            )}
          </div>

          {terminalCount > 0 && (
            <details
              className="queue-terminal-details"
              data-testid="release-terminal-history"
              open={pendingCount === 0 || terminalSelected}
            >
              <summary className="field-label">
                历史与已处理记录 ({terminalCount})
              </summary>
              <div className="queue-list">
                {terminalDrafts.map(renderDraftItem)}
                {terminalProposals.map(renderProposalItem)}
              </div>
            </details>
          )}
        </>
      )}
    </aside>
  );
};
