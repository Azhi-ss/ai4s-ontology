import React, { useEffect, useMemo, useState } from 'react';
import { ApiError, apiClient } from '../api/client';
import { ChromeIconButton, CloseModalIcon } from './common/ChromeIconButtons';
import {
  ATLAS_V1_MODULES,
  type AtlasModuleId,
  type GapCandidate,
  type GapConfirmationState,
  type GapType,
} from '../types/ontology';

import { isActionableGap } from './gapHelpers';

const GAP_TYPE_LABELS: Record<'all' | GapType, string> = {
  all: '全部缺口',
  pending_expert_review: '待专家审定',
  in_graph_missing_anchor: '已入图，缺证据锚点',
  historical_unconfirmed: '历史待确认项',
  missing_source_file: '来源文件未随包',
  owner_registered: '负责人登记',
};

const STATE_LABELS: Record<GapConfirmationState, string> = {
  unconfirmed: '待核实',
  owner_confirmed: '已确认',
  dismissed: '已忽略',
  linked_proposal: '已关联提案',
};

interface GapDrawerProps {
  open: boolean;
  domainId: string;
  domainName: string;
  gaps: GapCandidate[];
  loading: boolean;
  onClose: () => void;
  onLocateNode: (code: string) => void;
  onConvertGapToProposal: (gap: GapCandidate) => void;
  onGapsChanged: () => void;
}

export const GapDrawer: React.FC<GapDrawerProps> = ({
  open,
  domainId,
  domainName,
  gaps,
  loading,
  onClose,
  onLocateNode,
  onConvertGapToProposal,
  onGapsChanged,
}) => {
  const [filterType, setFilterType] = useState<'all' | GapType>('all');
  const [showAddForm, setShowAddForm] = useState(false);
  const [newSummary, setNewSummary] = useState('');
  const [newTargetCode, setNewTargetCode] = useState('');
  const [newModuleId, setNewModuleId] = useState<string>('');
  const [newDetail, setNewDetail] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [busyGapId, setBusyGapId] = useState<string | null>(null);
  const [confirmDismissGapId, setConfirmDismissGapId] = useState<string | null>(null);
  const [confirmDismissMsg, setConfirmDismissMsg] = useState<string>('');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const countsByType = useMemo(() => {
    const counts: Record<'all' | GapType, number> = {
      all: gaps.length,
      pending_expert_review: 0,
      in_graph_missing_anchor: 0,
      missing_source_file: 0,
      historical_unconfirmed: 0,
      owner_registered: 0,
    };
    for (const g of gaps) {
      if (g.gap_type in counts) {
        counts[g.gap_type] += 1;
      }
    }
    return counts;
  }, [gaps]);

  const actionableCount = useMemo(
    () => gaps.filter(isActionableGap).length,
    [gaps],
  );

  const filteredGaps = useMemo(() => {
    if (filterType === 'all') return gaps;
    return gaps.filter((g) => g.gap_type === filterType);
  }, [gaps, filterType]);

  if (!open) return null;

  const handleStateChange = async (
    gapId: string,
    state: GapConfirmationState,
    opts?: { cascade_close_proposal?: boolean },
  ) => {
    setBusyGapId(gapId);
    setErrorMsg(null);
    try {
      await apiClient.patchGap(domainId, gapId, state, opts);
      setConfirmDismissGapId(null);
      setConfirmDismissMsg('');
      onGapsChanged();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConfirmDismissGapId(gapId);
        setConfirmDismissMsg(err.message);
        return;
      }
      setErrorMsg(err instanceof Error ? err.message : '更新缺口状态失败');
    } finally {
      setBusyGapId(null);
    }
  };

  const handleCreateGap = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSummary.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await apiClient.createGap(domainId, {
        gap_type: 'owner_registered',
        module_id: (newModuleId || null) as AtlasModuleId | null,
        target_code: newTargetCode.trim() || null,
        summary: newSummary.trim(),
        evidence_detail: newDetail.trim(),
      });
      setNewSummary('');
      setNewTargetCode('');
      setNewModuleId('');
      setNewDetail('');
      setShowAddForm(false);
      onGapsChanged();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '登记缺口失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="drawer-backdrop" role="presentation" onClick={onClose}>
      <div
        className="drawer-panel"
        data-testid="gap-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="缺口候选抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-head-nowrap">
          <div className="drawer-head-main">
            <h2 style={{ fontSize: '18px', fontWeight: 700 }}>
              {domainName} · 缺口候选
            </h2>
            <p className="meta-text prose-measure" data-testid="gap-split-summary">
              待专家审定 {countsByType.pending_expert_review} 条 · 已入图，缺证据锚点{' '}
              {countsByType.in_graph_missing_anchor} 条（两类独立统计，互不混计）；需人处理{' '}
              {actionableCount} 条。
            </p>
          </div>
          <ChromeIconButton
            label="关闭"
            title="关闭缺口候选抽屉"
            icon={<CloseModalIcon size={16} />}
            onClick={onClose}
          />
        </div>

        {/* Category breakdown tabs */}
        <div className="row-wrap" data-testid="gap-category-counts">
          {(
            [
              'all',
              'pending_expert_review',
              'in_graph_missing_anchor',
              'historical_unconfirmed',
              'missing_source_file',
              'owner_registered',
            ] as Array<'all' | GapType>
          ).map((typeKey) => (
            <button
              key={typeKey}
              type="button"
              data-testid={`gap-filter-${typeKey}`}
              className={filterType === typeKey ? 'is-selected' : ''}
              onClick={() => setFilterType(typeKey)}
            >
              <span>{GAP_TYPE_LABELS[typeKey]}</span>
              <span className="meta-text">{countsByType[typeKey]}</span>
            </button>
          ))}
        </div>

        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <span className="meta-text">
            当前显示 {filteredGaps.length} 条记录
          </span>
          <button
            type="button"
            onClick={() => setShowAddForm((prev) => !prev)}
            aria-expanded={showAddForm}
          >
            {showAddForm ? '收起表单' : '登记新缺口'}
          </button>
        </div>

        {showAddForm && (
          <form className="subtle-region form-grid" onSubmit={handleCreateGap}>
            <div className="field-group">
              <label className="field-label" htmlFor="gap-create-summary">
                缺口摘要 *
              </label>
              <input
                id="gap-create-summary"
                type="text"
                required
                value={newSummary}
                onChange={(e) => setNewSummary(e.target.value)}
                placeholder="描述待核实或需补全的本体缺口"
              />
            </div>
            <div className="row-wrap">
              <div className="field-group" style={{ flex: '1 1 160px' }}>
                <label className="field-label" htmlFor="gap-create-target-code">
                  关联编码（可选）
                </label>
                <input
                  id="gap-create-target-code"
                  type="text"
                  value={newTargetCode}
                  onChange={(e) => setNewTargetCode(e.target.value)}
                  placeholder="如 E28ec1092f3"
                />
              </div>
              <div className="field-group" style={{ flex: '1 1 160px' }}>
                <label className="field-label" htmlFor="gap-create-module">
                  归属全景模块（可选）
                </label>
                <select
                  id="gap-create-module"
                  data-testid="gap-module-select"
                  value={newModuleId}
                  onChange={(e) => setNewModuleId(e.target.value)}
                >
                  <option value="">不限模块</option>
                  {ATLAS_V1_MODULES.map((mod) => (
                    <option key={mod.id} value={mod.id}>
                      {mod.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="gap-create-detail">
                核查细节与依据
              </label>
              <textarea
                id="gap-create-detail"
                rows={2}
                value={newDetail}
                onChange={(e) => setNewDetail(e.target.value)}
                placeholder="补充文献位置或缺失原因"
              />
            </div>
            <div className="row-wrap">
              <button type="submit" className="btn-primary" disabled={submitting}>
                {submitting ? '正在登记…' : '保存缺口'}
              </button>
            </div>
          </form>
        )}

        {errorMsg && (
          <div className="banner banner-error">
            <span>{errorMsg}</span>
          </div>
        )}

        {loading && gaps.length === 0 ? (
          <p className="meta-text">正在提取事实缺口候选…</p>
        ) : filteredGaps.length === 0 ? (
          <div className="subtle-region">
            <p className="meta-text">该分类下暂无缺口候选条目。</p>
          </div>
        ) : (
          <div className="stack-sm">
            {filteredGaps.map((gap) => (
              <article key={gap.gap_id} className="drawer-item">
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <div className="row-wrap">
                    <span className="tag">
                      {GAP_TYPE_LABELS[gap.gap_type] ?? gap.gap_type} ({gap.gap_type})
                    </span>
                    <span
                      className={`tag ${
                        gap.confirmation_state === 'owner_confirmed'
                          ? 'tag-success'
                          : gap.confirmation_state === 'linked_proposal'
                            ? 'tag-selected'
                            : gap.confirmation_state === 'dismissed'
                              ? ''
                              : 'tag-warning'
                      }`}
                    >
                      {STATE_LABELS[gap.confirmation_state] ?? gap.confirmation_state}
                    </span>
                    {gap.module_id && (
                      <span className="tag tag-selected">
                        {ATLAS_V1_MODULES.find((mod) => mod.id === gap.module_id)?.name || '所属模块'}
                      </span>
                    )}
                    {gap.stage && <span className="tag">{gap.stage}</span>}
                  </div>
                  <span className="meta-text code-id">{gap.gap_id}</span>
                </div>

                <strong className="wrap-anywhere">{gap.summary}</strong>

                {gap.evidence_detail && (
                  <p className="meta-text wrap-anywhere prose-measure">
                    {gap.evidence_detail}
                  </p>
                )}

                <div className="row-wrap">
                  <button
                    type="button"
                    data-testid="btn-gap-to-proposal"
                    onClick={() => onConvertGapToProposal(gap)}
                  >
                    转为变更提案
                  </button>
                  {gap.target_code && gap.gap_type !== 'missing_source_file' && (
                    <button
                      type="button"
                      onClick={() => {
                        onLocateNode(gap.target_code!);
                        onClose();
                      }}
                    >
                      定位 {gap.target_name || gap.target_code}
                    </button>
                  )}
                  {gap.confirmation_state !== 'owner_confirmed' && (
                    <button
                      type="button"
                      disabled={busyGapId === gap.gap_id}
                      onClick={() => handleStateChange(gap.gap_id, 'owner_confirmed')}
                    >
                      确认缺口
                    </button>
                  )}
                  {gap.confirmation_state !== 'dismissed' && (
                    <button
                      type="button"
                      data-testid={`btn-gap-dismiss-${gap.gap_id}`}
                      disabled={busyGapId === gap.gap_id}
                      onClick={() => {
                        if (
                          gap.confirmation_state === 'linked_proposal' &&
                          gap.linked_proposal_id
                        ) {
                          setConfirmDismissGapId(gap.gap_id);
                          setConfirmDismissMsg(
                            `该缺口已关联提案 ${gap.linked_proposal_id}，忽略时将同步驳回关闭关联提案。是否继续？`,
                          );
                          return;
                        }
                        void handleStateChange(gap.gap_id, 'dismissed');
                      }}
                    >
                      忽略
                    </button>
                  )}
                </div>

                {confirmDismissGapId === gap.gap_id && (
                  <div
                    className="banner banner-warning stack-sm"
                    data-testid={`gap-cascade-confirm-${gap.gap_id}`}
                    role="alert"
                  >
                    <span className="wrap-anywhere">{confirmDismissMsg}</span>
                    <div className="row-wrap">
                      <button
                        type="button"
                        className="btn-danger"
                        data-testid="btn-confirm-cascade-dismiss"
                        disabled={busyGapId === gap.gap_id}
                        onClick={() =>
                          void handleStateChange(gap.gap_id, 'dismissed', {
                            cascade_close_proposal: true,
                          })
                        }
                      >
                        确认同步忽略
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setConfirmDismissGapId(null);
                          setConfirmDismissMsg('');
                        }}
                      >
                        取消
                      </button>
                    </div>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
