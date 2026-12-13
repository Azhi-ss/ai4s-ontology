import React from 'react';
import type { ChangeProposal, DraftSummary } from '../../types/ontology';
import { DRAFT_STATUS_LABELS, SOURCE_MODE_LABELS } from '../termHelpers';

interface ReleaseQueueSidebarProps {
  activeDrafts: DraftSummary[];
  activeProposals: ChangeProposal[];
  activeHeadVersion: string;
  effectiveDraftId: string | null;
  isImportPrimary: boolean;
  onOpenImportModal: () => void;
  onSelectDraftId: (draftId: string) => void;
  onLocateNode: (code: string) => void;
}

export const ReleaseQueueSidebar: React.FC<ReleaseQueueSidebarProps> = ({
  activeDrafts,
  activeProposals,
  activeHeadVersion,
  effectiveDraftId,
  isImportPrimary,
  onOpenImportModal,
  onSelectDraftId,
  onLocateNode,
}) => {
  return (
    <aside className="releases-queue-pane" aria-label="待处理队列">
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <strong>待处理队列 ({activeDrafts.length + activeProposals.length})</strong>
        <button
          type="button"
          className={isImportPrimary ? 'btn-primary' : ''}
          data-testid="btn-open-import-modal"
          onClick={onOpenImportModal}
        >
          导入草稿
        </button>
      </div>

      <div className="queue-list">
        <span className="field-label">议题与草稿 ({activeDrafts.length})</span>
        {activeDrafts.length === 0 ? (
          <p className="meta-text">
            当前领域暂无待审草稿，可点击上方「导入草稿」，或前往「智能体 · 建本体」对话生成并提交草稿。
          </p>
        ) : (
          activeDrafts.map((d) => {
            const isSelected = d.draft_id === effectiveDraftId;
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
                  <strong className="wrap-anywhere">{d.title}</strong>
                  <span className={`tag ${statusTone}`}>
                    {DRAFT_STATUS_LABELS[d.status] ?? d.status}
                  </span>
                </div>
                <div className="row-wrap meta-text">
                  <span>{SOURCE_MODE_LABELS[d.generation_mode] ?? d.generation_mode}</span>
                  <span>·</span>
                  <span>基线 {d.baseline_version}</span>
                  <span>·</span>
                  <span>{d.draft_label}</span>
                </div>
              </button>
            );
          })
        )}
      </div>

      <div className="queue-list" data-testid="proposal-list">
        <span className="field-label">变更提案 ({activeProposals.length})</span>
        {activeProposals.length === 0 ? (
          <p className="meta-text">暂无变更提案，可从图谱节点或事实缺口抽屉发起。</p>
        ) : (
          activeProposals.map((prop) => (
            <div
              key={prop.proposal_id}
              className="proposal-queue-item"
              data-testid={`proposal-list-item-${prop.proposal_id}`}
            >
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <strong className="wrap-anywhere">{prop.title}</strong>
                <span className="tag">{prop.status}</span>
              </div>
              <div className="row-wrap meta-text">
                <span>{prop.gap_id ? `缺口 ${prop.gap_id}` : '节点提改'}</span>
                <span>·</span>
                <span>基线 {prop.baseline_version || activeHeadVersion}</span>
              </div>
              <p className="meta-text wrap-anywhere">{prop.rationale}</p>
              {prop.target_code && (
                <div>
                  <button
                    type="button"
                    onClick={() => onLocateNode(prop.target_code!)}
                  >
                    定位 {prop.target_code}
                  </button>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </aside>
  );
};
