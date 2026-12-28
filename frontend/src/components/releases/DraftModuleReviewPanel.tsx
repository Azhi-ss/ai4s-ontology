import React from 'react';
import type {
  AtlasModuleFilterId,
  AtlasModuleId,
  DraftModuleSummaryItem,
} from '../../types/ontology';
import { stripModulePrefix } from '../termHelpers';

interface DraftModuleReviewPanelProps {
  moduleSummary: DraftModuleSummaryItem[];
  selectedModuleFilter: AtlasModuleFilterId;
  isReleasedOrRejected: boolean;
  actionBusy: string | null;
  onSelectModuleFilter: (mod: AtlasModuleFilterId) => void;
  onUpdateModuleReview: (
    moduleId: AtlasModuleId,
    status: 'approved' | 'changes_requested' | 'pending',
  ) => void;
}

const REVIEW_BADGE_CLASS: Record<DraftModuleSummaryItem['review_status'], string> = {
  approved: 'tag tag-success',
  changes_requested: 'tag tag-warning',
  pending: 'tag tag-selected',
  untouched: 'tag',
  unbuilt: 'tag',
};

export const DraftModuleReviewPanel: React.FC<DraftModuleReviewPanelProps> = ({
  moduleSummary,
  selectedModuleFilter,
  isReleasedOrRejected,
  actionBusy,
  onSelectModuleFilter,
  onUpdateModuleReview,
}) => {
  if (!moduleSummary || moduleSummary.length === 0) return null;

  const touchedModules = moduleSummary.filter((m) => m.touched_count > 0);
  const approvedTouched = touchedModules.filter((m) => m.review_status === 'approved').length;

  return (
    <section
      className="release-module-review-card"
      data-testid="release-module-review-panel"
      aria-label="按模块分工审定与分区成熟度"
    >
      <div className="release-module-review-head">
        <div>
          <strong style={{ fontSize: '14px' }}>
            按模块分工审定与分区成熟度（同一材料统一大图八分区）
          </strong>
          <p className="meta-text">
            各学科/产线专家可按职责筛选并独立标记所负责分区的审定结论；已审定变更分区{' '}
            <strong>
              {approvedTouched}/{touchedModules.length}
            </strong>
          </p>
        </div>
        {selectedModuleFilter !== 'all' && (
          <button
            type="button"
            className="builder-preset-chip"
            data-testid="release-module-filter-reset"
            onClick={() => onSelectModuleFilter('all')}
          >
            查看全部 8 分区
          </button>
        )}
      </div>

      <div className="release-module-review-grid">
        {moduleSummary.map((item) => {
          const isSelected = selectedModuleFilter === item.module_id;
          const isUnbuilt = item.merged_count === 0 && item.touched_count === 0;
          const canSignOff = !isReleasedOrRejected && (item.touched_count > 0 || item.merged_count > 0);
          return (
            <div
              key={item.module_id}
              data-testid={`release-mod-card-${item.module_id}`}
              className={`release-mod-cell ${isSelected ? 'is-selected' : ''} ${
                isUnbuilt ? 'is-unbuilt' : ''
              }`}
            >
              <div className="release-mod-cell-top">
                <button
                  type="button"
                  className="release-mod-cell-name"
                  data-testid={`release-mod-filter-btn-${item.module_id}`}
                  onClick={() =>
                    onSelectModuleFilter(isSelected ? 'all' : item.module_id)
                  }
                >
                  {item.module_name}
                </button>
                <span
                  className={REVIEW_BADGE_CLASS[item.review_status]}
                  data-testid={`release-mod-status-${item.module_id}`}
                >
                  {item.maturity_label}
                </span>
              </div>

              <div className="release-mod-cell-meta">
                图谱规模：{item.merged_count} 项
                {item.touched_count > 0
                  ? ` · 本草稿 +${item.added_count} / ~${item.modified_count} / -${item.removed_count}`
                  : ' · 本草稿无改动'}
              </div>

              {item.reviewer && (
                <div className="release-mod-cell-meta">
                  审定人：{item.reviewer}
                  {item.comment ? `（${stripModulePrefix(item.comment)}）` : ''}
                </div>
              )}

              {canSignOff && item.touched_count > 0 && (
                <div className="release-mod-cell-actions">
                  <button
                    type="button"
                    className={`release-mod-signoff-btn ${
                      item.review_status === 'approved' ? 'is-approved' : ''
                    }`}
                    data-testid={`btn-module-approve-${item.module_id}`}
                    disabled={actionBusy !== null}
                    onClick={() =>
                      onUpdateModuleReview(
                        item.module_id,
                        item.review_status === 'approved' ? 'pending' : 'approved',
                      )
                    }
                  >
                    {item.review_status === 'approved' ? '✓ 已审定就绪' : '标记本分区已审定'}
                  </button>
                  <button
                    type="button"
                    className={`release-mod-signoff-btn ${
                      item.review_status === 'changes_requested' ? 'is-warn' : ''
                    }`}
                    data-testid={`btn-module-request-changes-${item.module_id}`}
                    disabled={actionBusy !== null}
                    onClick={() =>
                      onUpdateModuleReview(item.module_id, 'changes_requested')
                    }
                  >
                    需修订
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
};
