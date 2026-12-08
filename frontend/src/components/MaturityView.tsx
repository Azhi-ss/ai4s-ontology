import React, { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import type {
  MaturityCell,
  MaturityMatrixResponse,
  ProcessStageId,
} from '../types/ontology';

const SOURCE_KIND_LABELS: Record<string, string> = {
  seed_demo: '演示种子 (seed_demo)',
  rule_derived: '规则推导 (rule_derived)',
  owner_confirmed: '负责人确认 (owner_confirmed)',
};

const LEVEL_NAMES: Record<number, string> = {
  0: '0 级 · 空 / 未覆盖',
  1: '1 级 · 草案',
  2: '2 级 · 可审',
  3: '3 级 · 项目回流',
};

interface MaturityMatrixViewProps {
  matrix: MaturityMatrixResponse | null;
  loading: boolean;
  error: string | null;
  onSelectCell: (domainId: string, stage: ProcessStageId) => void;
  onRefresh: () => void;
}

export const MaturityMatrixView: React.FC<MaturityMatrixViewProps> = ({
  matrix,
  loading,
  error,
  onSelectCell,
  onRefresh,
}) => {
  if (loading && !matrix) {
    return (
      <section className="panel">
        <p>正在加载全域成熟度矩阵…</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="panel">
        <div className="banner banner-error">
          <span>加载成熟度矩阵失败：{error}</span>
          <button type="button" onClick={onRefresh}>
            重新加载
          </button>
        </div>
      </section>
    );
  }

  if (!matrix) {
    return (
      <section className="panel">
        <p>暂无成熟度评估矩阵数据。</p>
      </section>
    );
  }

  return (
    <section className="panel stack-md" aria-label="全域工艺环节成熟度矩阵">
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <div className="stack-sm">
          <h2 style={{ fontSize: '20px', fontWeight: 800 }}>
            材料领域 × 工艺环节 成熟度矩阵
          </h2>
          <p className="meta-text prose-measure">
            严格区分演示种子（seed_demo）、环节映射推导与负责人附证据确认；点击任意单元格可联动过滤对应领域的 Atlas 图谱节点。
          </p>
        </div>
        <button type="button" onClick={onRefresh}>
          刷新矩阵
        </button>
      </div>

      {matrix.empty_demo_note && (
        <div className="banner banner-warning">
          <span>空态演示说明：{matrix.empty_demo_note}</span>
        </div>
      )}

      <div className="matrix-table-wrap">
        <table className="matrix-table" data-testid="maturity-matrix">
          <thead>
            <tr>
              <th style={{ minWidth: '150px' }}>领域</th>
              {matrix.cols.map((col) => (
                <th key={col.id} style={{ minWidth: '210px' }}>
                  {col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.rows.map((row) => (
              <tr key={row.id}>
                <td>
                  <strong>{row.label}</strong>
                  <div className="meta-text mono">{row.id}</div>
                </td>
                {matrix.cols.map((col) => {
                  const cell: MaturityCell | undefined = matrix.cells?.[row.id]?.[col.id];
                  const lvl = cell?.level ?? null;
                  const levelClass = lvl !== null ? `level-${lvl}` : '';
                  const levelText =
                    lvl !== null
                      ? matrix.levels?.[String(lvl)] ?? LEVEL_NAMES[lvl] ?? `${lvl} 级`
                      : '待评估';
                  return (
                    <td key={col.id}>
                      <button
                        type="button"
                        data-testid={`maturity-cell-${row.id}-${col.id}`}
                        className={`matrix-cell-btn ${levelClass}`}
                        onClick={() => onSelectCell(row.id, col.id)}
                      >
                        <div
                          className="row-wrap"
                          style={{ width: '100%', justifyContent: 'space-between' }}
                        >
                          <span className="tag stat-num">
                            {lvl !== null ? `L${lvl}` : '待评'} · {levelText}
                          </span>
                          {cell?.source_kind && (
                            <span
                              className={`tag ${
                                cell.source_kind === 'owner_confirmed'
                                  ? 'tag-success'
                                  : cell.source_kind === 'seed_demo'
                                    ? 'tag-warning'
                                    : ''
                              }`}
                            >
                              {cell.source_kind}
                            </span>
                          )}
                        </div>
                        <p className="meta-text wrap-anywhere">
                          {cell?.note || (lvl === 0 ? '空态演示单元：尚无正式覆盖条目' : '点击定位图谱节点')}
                        </p>
                        <span className="meta-text">
                          证据引用：{cell?.evidence_refs?.length ?? 0} 条
                        </span>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
};

interface DomainMaturityDrawerProps {
  open: boolean;
  domainId: string;
  domainName: string;
  matrix: MaturityMatrixResponse | null;
  stageCounts: Record<string, number>;
  onClose: () => void;
  onJumpToStage: (stage: ProcessStageId) => void;
  onUpdated: () => void;
}

export const DomainMaturityDrawer: React.FC<DomainMaturityDrawerProps> = ({
  open,
  domainId,
  domainName,
  matrix,
  stageCounts,
  onClose,
  onJumpToStage,
  onUpdated,
}) => {
  const [editingStage, setEditingStage] = useState<ProcessStageId | null>(null);
  const [editLevel, setEditLevel] = useState<string>('1');
  const [editNote, setEditNote] = useState('');
  const [editRefs, setEditRefs] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    setEditingStage(null);
    setSaveError(null);
  }, [domainId, open]);

  if (!open) return null;

  const cols = matrix?.cols ?? [
    { id: 'recipe' as ProcessStageId, label: '实验与配方' },
    { id: 'process' as ProcessStageId, label: '工艺过程' },
    { id: 'characterize' as ProcessStageId, label: '表征与检测' },
    { id: 'quality' as ProcessStageId, label: '质量控制' },
  ];

  const startEdit = (stage: ProcessStageId, cell?: MaturityCell) => {
    setEditingStage(stage);
    setEditLevel(cell?.level !== null && cell?.level !== undefined ? String(cell.level) : '1');
    setEditNote(cell?.note ?? '');
    setEditRefs((cell?.evidence_refs ?? []).join(', '));
    setSaveError(null);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingStage) return;
    setSaving(true);
    setSaveError(null);
    try {
      const parsedLevel = editLevel === '' ? null : (Number(editLevel) as 0 | 1 | 2 | 3);
      const refs = editRefs
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      await apiClient.updateMaturity(domainId, editingStage, {
        level: parsedLevel,
        note: editNote,
        evidence_refs: refs,
      });
      setEditingStage(null);
      onUpdated();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : '保存成熟度失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="drawer-backdrop" role="presentation" onClick={onClose}>
      <div
        className="drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-label="当前领域成熟度抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <div>
            <h2 style={{ fontSize: '18px', fontWeight: 800 }}>
              {domainName} · 四环节成熟度
            </h2>
            <p className="meta-text">
              展示各工艺环节覆盖条目与评估来源（seed_demo / owner_confirmed）
            </p>
          </div>
          <button type="button" onClick={onClose}>
            关闭抽屉
          </button>
        </div>

        {matrix?.empty_demo_note && (
          <div className="banner banner-warning">
            <span className="meta-text" style={{ color: 'inherit' }}>
              {matrix.empty_demo_note}
            </span>
          </div>
        )}

        <div className="stack-md">
          {cols.map((col) => {
            const cell = matrix?.cells?.[domainId]?.[col.id];
            const lvl = cell?.level ?? null;
            const count = stageCounts[col.id] ?? 0;
            const isEditing = editingStage === col.id;
            return (
              <div key={col.id} className="inner-box stack-sm">
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <strong>{col.label}</strong>
                  <div className="row-wrap">
                    <span className="tag stat-num">映射条目：{count}</span>
                    <span className="tag tag-selected">
                      {lvl !== null ? LEVEL_NAMES[lvl] ?? `L${lvl}` : '待评估'}
                    </span>
                  </div>
                </div>

                <div className="row-wrap">
                  {cell?.source_kind && (
                    <span
                      className={`tag ${
                        cell.source_kind === 'owner_confirmed'
                          ? 'tag-success'
                          : 'tag-warning'
                      }`}
                    >
                      {SOURCE_KIND_LABELS[cell.source_kind] ?? cell.source_kind}
                    </span>
                  )}
                  {cell?.updated_by && (
                    <span className="meta-text">更新人：{cell.updated_by}</span>
                  )}
                </div>

                <p className="meta-text prose-measure">
                  {cell?.note || '暂无评估依据说明'}
                </p>

                {cell?.evidence_refs && cell.evidence_refs.length > 0 && (
                  <p className="meta-text mono wrap-anywhere">
                    证据：{cell.evidence_refs.join(', ')}
                  </p>
                )}

                <div className="row-wrap">
                  <button
                    type="button"
                    onClick={() => {
                      onJumpToStage(col.id);
                      onClose();
                    }}
                  >
                    定位图谱环节
                  </button>
                  <button type="button" onClick={() => startEdit(col.id, cell)}>
                    负责人确认评级
                  </button>
                </div>

                {isEditing && (
                  <form className="subtle-box form-grid" onSubmit={handleSave}>
                    <div className="field-group">
                      <label className="field-label">成熟度等级</label>
                      <select
                        value={editLevel}
                        onChange={(e) => setEditLevel(e.target.value)}
                      >
                        <option value="0">0 级 · 空 / 未覆盖</option>
                        <option value="1">1 级 · 草案</option>
                        <option value="2">2 级 · 可审</option>
                        <option value="3">3 级 · 项目回流</option>
                        <option value="">待评估</option>
                      </select>
                    </div>
                    <div className="field-group">
                      <label className="field-label">评估说明</label>
                      <textarea
                        rows={2}
                        value={editNote}
                        onChange={(e) => setEditNote(e.target.value)}
                        placeholder="填写评估依据与范围说明"
                      />
                    </div>
                    <div className="field-group">
                      <label className="field-label">证据编码/文献引用（逗号分隔）*</label>
                      <input
                        type="text"
                        required
                        value={editRefs}
                        onChange={(e) => setEditRefs(e.target.value)}
                        placeholder="如 src_01, LFP_E_012"
                      />
                    </div>
                    {saveError && <p className="meta-text" style={{ color: 'var(--design-semantic-error)' }}>{saveError}</p>}
                    <div className="row-wrap">
                      <button type="submit" className="btn-primary" disabled={saving}>
                        {saving ? '正在保存…' : '保存负责人确认'}
                      </button>
                      <button type="button" onClick={() => setEditingStage(null)}>
                        取消
                      </button>
                    </div>
                  </form>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
