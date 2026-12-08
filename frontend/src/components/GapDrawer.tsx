import React, { useMemo, useState } from 'react';
import { apiClient } from '../api/client';
import type {
  GapCandidate,
  GapConfirmationState,
  GapType,
  ProcessStageId,
} from '../types/ontology';

const GAP_TYPE_LABELS: Record<'all' | GapType, string> = {
  all: '全部缺口',
  candidate_or_missing_quote: '候选/缺原文引句',
  missing_source_file: '来源文件未随包',
  historical_unconfirmed: '历史待确认项',
  owner_registered: '负责人登记',
};

const STATE_LABELS: Record<GapConfirmationState, string> = {
  unconfirmed: '待核实',
  owner_confirmed: '负责人已确认',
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
  const [newStage, setNewStage] = useState<string>('');
  const [newDetail, setNewDetail] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [busyGapId, setBusyGapId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const countsByType = useMemo(() => {
    const counts: Record<'all' | GapType, number> = {
      all: gaps.length,
      candidate_or_missing_quote: 0,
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

  const filteredGaps = useMemo(() => {
    if (filterType === 'all') return gaps;
    return gaps.filter((g) => g.gap_type === filterType);
  }, [gaps, filterType]);

  if (!open) return null;

  const handleStateChange = async (gapId: string, state: GapConfirmationState) => {
    setBusyGapId(gapId);
    setErrorMsg(null);
    try {
      await apiClient.patchGap(domainId, gapId, state);
      onGapsChanged();
    } catch (err) {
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
        stage: (newStage || null) as ProcessStageId | null,
        target_code: newTargetCode.trim() || null,
        summary: newSummary.trim(),
        evidence_detail: newDetail.trim(),
      });
      setNewSummary('');
      setNewTargetCode('');
      setNewStage('');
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
        aria-label="缺口候选与补全建议抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <div>
            <h2 style={{ fontSize: '18px', fontWeight: 800 }}>
              {domainName} · 缺口候选
            </h2>
            <p className="meta-text prose-measure">
              仅从可核事实（缺引句/缺源文件/历史待确认项）提取，未经负责人确认前不构成确定缺失。
            </p>
          </div>
          <button type="button" onClick={onClose}>
            关闭抽屉
          </button>
        </div>

        <div className="row-wrap">
          {(
            [
              'all',
              'candidate_or_missing_quote',
              'missing_source_file',
              'historical_unconfirmed',
              'owner_registered',
            ] as Array<'all' | GapType>
          ).map((typeKey) => (
            <button
              key={typeKey}
              type="button"
              data-testid={`gap-filter-${typeKey}`}
              className={filterType === typeKey ? 'is-active' : ''}
              onClick={() => setFilterType(typeKey)}
            >
              <span>{GAP_TYPE_LABELS[typeKey]}</span>
              <span className="tag stat-num">{countsByType[typeKey]}</span>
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
            {showAddForm ? '收起登记表单' : '登记新缺口'}
          </button>
        </div>

        {showAddForm && (
          <form className="subtle-box form-grid" onSubmit={handleCreateGap}>
            <div className="field-group">
              <label className="field-label">缺口摘要 *</label>
              <input
                type="text"
                required
                value={newSummary}
                onChange={(e) => setNewSummary(e.target.value)}
                placeholder="描述待核实或需补全的本体缺口"
              />
            </div>
            <div className="row-wrap">
              <div className="field-group" style={{ flex: '1 1 160px' }}>
                <label className="field-label">关联编码（可选）</label>
                <input
                  type="text"
                  value={newTargetCode}
                  onChange={(e) => setNewTargetCode(e.target.value)}
                  placeholder="如 LFP_E_001"
                />
              </div>
              <div className="field-group" style={{ flex: '1 1 160px' }}>
                <label className="field-label">工艺环节（可选）</label>
                <select value={newStage} onChange={(e) => setNewStage(e.target.value)}>
                  <option value="">不限环节</option>
                  <option value="recipe">实验与配方</option>
                  <option value="process">工艺过程</option>
                  <option value="characterize">表征与检测</option>
                  <option value="quality">质量控制</option>
                </select>
              </div>
            </div>
            <div className="field-group">
              <label className="field-label">核查细节与依据</label>
              <textarea
                rows={2}
                value={newDetail}
                onChange={(e) => setNewDetail(e.target.value)}
                placeholder="补充文献位置或缺失原因"
              />
            </div>
            <div className="row-wrap">
              <button type="submit" className="btn-primary" disabled={submitting}>
                {submitting ? '正在登记…' : '保存缺口条目'}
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
          <div className="inner-box">
            <p className="meta-text">该分类下暂无缺口候选条目。</p>
          </div>
        ) : (
          <div className="stack-md">
            {filteredGaps.map((gap) => (
              <article key={gap.gap_id} className="inner-box stack-sm">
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
                    {gap.stage && <span className="tag">{gap.stage}</span>}
                  </div>
                  <span className="meta-text mono">{gap.gap_id}</span>
                </div>

                <strong className="wrap-anywhere">{gap.summary}</strong>

                {gap.target_code && (
                  <div className="row-wrap">
                    <span className="meta-text">涉及条目：</span>
                    <button
                      type="button"
                      onClick={() => {
                        onLocateNode(gap.target_code!);
                        onClose();
                      }}
                    >
                      定位 {gap.target_name ? `${gap.target_name} (${gap.target_code})` : gap.target_code}
                    </button>
                  </div>
                )}

                {gap.evidence_detail && (
                  <p className="meta-text wrap-anywhere prose-measure">
                    {gap.evidence_detail}
                  </p>
                )}

                <div className="row-wrap">
                  <button
                    type="button"
                    data-testid="btn-gap-to-proposal"
                    className="btn-primary"
                    onClick={() => onConvertGapToProposal(gap)}
                  >
                    转为变更提案
                  </button>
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
                      disabled={busyGapId === gap.gap_id}
                      onClick={() => handleStateChange(gap.gap_id, 'dismissed')}
                    >
                      忽略
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
