import React, { useEffect, useState } from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type ChangeProposal,
} from '../../types/ontology';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';

export const PROPOSAL_STATUS_LABELS: Record<ChangeProposal['status'], string> = {
  open: '待处理',
  linked_draft: '已关联草稿',
  resolved: '已解决',
  rejected: '已驳回',
};

export function getProposalStatusTone(status: ChangeProposal['status']): string {
  if (status === 'resolved') return 'tag-success';
  if (status === 'rejected') return 'tag-error';
  if (status === 'linked_draft') return 'tag-selected';
  return 'tag-warning';
}

interface ProposalDetailPanelProps {
  proposal: ChangeProposal;
  activeHeadVersion: string;
  busy: boolean;
  errorMsg: string | null;
  onUpdateStatus: (
    proposalId: string,
    status: ChangeProposal['status'],
    reviewComment: string,
  ) => void;
  onLocateNode: (code: string) => void;
  onOpenBuilderFromProposal?: (proposal: ChangeProposal) => void;
}

export const ProposalDetailPanel: React.FC<ProposalDetailPanelProps> = ({
  proposal,
  activeHeadVersion,
  busy,
  errorMsg,
  onUpdateStatus,
  onLocateNode,
  onOpenBuilderFromProposal,
}) => {
  const [comment, setComment] = useState(proposal.review_comment || '');

  useEffect(() => {
    setComment(proposal.review_comment || '');
  }, [proposal.proposal_id, proposal.review_comment]);

  const modMeta =
    proposal.module_id && proposal.module_id in ATLAS_V1_MODULE_MAP
      ? ATLAS_V1_MODULE_MAP[proposal.module_id as AtlasModuleId]
      : null;
  const isTerminal = proposal.status === 'resolved' || proposal.status === 'rejected';

  return (
    <section
      className="flow-stage stack-md"
      data-testid="proposal-detail-panel"
      aria-label="变更提案详情"
    >
      <div className="drawer-head-nowrap">
        <div className="drawer-head-main stack-sm">
          <h3 style={{ fontSize: '16px', fontWeight: 700 }}>{proposal.title}</h3>
          <div className="row-wrap">
            <span className={`tag ${getProposalStatusTone(proposal.status)}`}>
              {PROPOSAL_STATUS_LABELS[proposal.status] ?? proposal.status}
            </span>
            <span className="tag code-id">{proposal.proposal_id}</span>
            <span
              className="tag"
              title={formatVersionTitle(proposal.baseline_version || activeHeadVersion)}
            >
              基线 {formatDisplayVersion(proposal.baseline_version || activeHeadVersion)}
            </span>
            {proposal.module_id && (
              <span className="tag tag-selected">
                {modMeta?.name || (proposal.module_id ? '所属模块' : '')}
              </span>
            )}
            {proposal.stage && <span className="tag">环节：{proposal.stage}</span>}
          </div>
        </div>
        {proposal.target_code && (
          <button
            type="button"
            className="drawer-close-btn"
            onClick={() => onLocateNode(proposal.target_code!)}
          >
            定位 {proposal.target_code}
          </button>
        )}
      </div>

      <div className="subtle-region stack-sm">
        <span className="field-label">修订理由与依据</span>
        <p className="wrap-anywhere prose-measure">{proposal.rationale || '（无补充理由）'}</p>
        {proposal.gap_id && (
          <span className="meta-text code-id">关联缺口：{proposal.gap_id}</span>
        )}
        <span className="meta-text">
          发起人：{proposal.proposed_by || '领域负责人'} · 创建于 {proposal.created_at || '—'}
        </span>
      </div>

      {Object.keys(proposal.proposed_change || {}).length > 0 && (
        <div className="subtle-region stack-sm">
          <span className="field-label">建议变更内容 (JSON)</span>
          <pre className="bash-output-pre" style={{ maxHeight: '220px' }}>
            {JSON.stringify(proposal.proposed_change, null, 2)}
          </pre>
        </div>
      )}

      {errorMsg && (
        <div className="banner banner-error">
          <span className="wrap-anywhere">{errorMsg}</span>
        </div>
      )}

      <div className="subtle-region form-grid">
        <div className="field-group">
          <label className="field-label" htmlFor="proposal-review-comment-input">
            处置意见 / 审核备注
          </label>
          <textarea
            id="proposal-review-comment-input"
            data-testid="proposal-review-comment-input"
            rows={2}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="记录已解决依据、驳回原因或后续建本体说明"
            disabled={busy}
          />
        </div>

        <div className="row-wrap">
          {!isTerminal && (
            <>
              <button
                type="button"
                className="btn-primary"
                data-testid="btn-proposal-resolve"
                disabled={busy}
                onClick={() => onUpdateStatus(proposal.proposal_id, 'resolved', comment.trim())}
              >
                {busy ? '处理中…' : '标记已解决'}
              </button>
              <button
                type="button"
                className="btn-danger"
                data-testid="btn-proposal-reject"
                disabled={busy}
                onClick={() => onUpdateStatus(proposal.proposal_id, 'rejected', comment.trim())}
              >
                驳回提案
              </button>
            </>
          )}
          {isTerminal && (
            <button
              type="button"
              data-testid="btn-proposal-reopen"
              disabled={busy}
              onClick={() => onUpdateStatus(proposal.proposal_id, 'open', comment.trim())}
            >
              重新打开提案
            </button>
          )}
          {onOpenBuilderFromProposal && (
            <button
              type="button"
              data-testid="btn-proposal-open-builder"
              onClick={() => onOpenBuilderFromProposal(proposal)}
            >
              去建本体处理
            </button>
          )}
        </div>
      </div>
    </section>
  );
};
