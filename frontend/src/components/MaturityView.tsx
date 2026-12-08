import React, { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import type {
  MaturityCell,
  MaturityMatrixResponse,
  ProcessStageId,
} from '../types/ontology';

const CONCISE_LEVEL_NAMES: Record<number, string> = {
  0: 'L0 尚无本体',
  1: 'L1 草案',
  2: 'L2 可审',
  3: 'L3 项目回流',
};

const SOURCE_KIND_LABELS: Record<string, string> = {
  seed_demo: '演示种子 (seed_demo)',
  rule_derived: '规则推导 (rule_derived)',
  owner_confirmed: '负责人确认 (owner_confirmed)',
};

interface MaturityMatrixViewProps {
  matrix: MaturityMatrixResponse | null;
  loading: boolean;
  error: string | null;
  selectedDomainId: string;
  onViewInAtlas: (domainId: string, stage: ProcessStageId) => void;
  onRefresh: () => void;
}

export const MaturityMatrixView: React.FC<MaturityMatrixViewProps> = ({
  matrix,
  loading,
  error,
  selectedDomainId,
  onViewInAtlas,
  onRefresh,
}) => {
  const [activeCoord, setActiveCoord] = useState<{
    domainId: string;
    stage: ProcessStageId;
  } | null>(null);
  const [stageCountsByDomain, setStageCountsByDomain] = useState<
    Record<string, Record<string, number>>
  >({});
  const [editing, setEditing] = useState(false);
  const [editLevel, setEditLevel] = useState('1');
  const [editNote, setEditNote] = useState('');
  const [editRefs, setEditRefs] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (!matrix || matrix.rows.length === 0 || matrix.cols.length === 0) return;
    setActiveCoord((prev) => {
      if (
        prev &&
        matrix.rows.some((r) => r.id === prev.domainId) &&
        matrix.cols.some((c) => c.id === prev.stage)
      ) {
        return prev;
      }
      const fallbackDom =
        matrix.rows.find((r) => r.id === selectedDomainId)?.id ?? matrix.rows[0].id;
      return { domainId: fallbackDom, stage: matrix.cols[0].id };
    });
  }, [matrix, selectedDomainId]);

  useEffect(() => {
    setEditing(false);
    setSaveError(null);
    if (!activeCoord) return;
    if (stageCountsByDomain[activeCoord.domainId]) return;
    const rowMeta = matrix?.rows.find((r) => r.id === activeCoord.domainId);
    const headVer = rowMeta?.head_version || '';
    if (!headVer) return;
    let cancelled = false;
    apiClient
      .getDomainBundle(activeCoord.domainId, headVer)
      .then((res) => {
        if (!cancelled) {
          setStageCountsByDomain((prev) => ({
            ...prev,
            [activeCoord.domainId]: res.stage_counts ?? {},
          }));
        }
      })
      .catch(() => {
        // Keep best-effort counts
      });
    return () => {
      cancelled = true;
    };
  }, [activeCoord, stageCountsByDomain]);

  if (loading && !matrix) {
    return (
      <section className="page-surface surface-pane">
        <p className="meta-text">正在加载全域成熟度矩阵…</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="page-surface surface-pane">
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
      <section className="page-surface surface-pane">
        <p className="meta-text">暂无成熟度矩阵数据。</p>
      </section>
    );
  }

  const resolvedCoord = activeCoord ?? {
    domainId: matrix.rows[0]?.id ?? '',
    stage: matrix.cols[0]?.id ?? 'recipe',
  };
  const activeRow = matrix.rows.find((r) => r.id === resolvedCoord.domainId);
  const activeCol = matrix.cols.find((c) => c.id === resolvedCoord.stage);
  const activeCell: MaturityCell | undefined =
    matrix.cells?.[resolvedCoord.domainId]?.[resolvedCoord.stage];
  const activeStageNodeCount =
    stageCountsByDomain[resolvedCoord.domainId]?.[resolvedCoord.stage];

  const startEdit = () => {
    setEditLevel(
      activeCell?.level !== null && activeCell?.level !== undefined
        ? String(activeCell.level)
        : '1',
    );
    setEditNote(activeCell?.note ?? '');
    setEditRefs((activeCell?.evidence_refs ?? []).join(', '));
    setSaveError(null);
    setEditing(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resolvedCoord.domainId) return;
    setSaving(true);
    setSaveError(null);
    try {
      const parsedLevel = editLevel === '' ? null : (Number(editLevel) as 0 | 1 | 2 | 3);
      const refs = editRefs
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      await apiClient.updateMaturity(resolvedCoord.domainId, resolvedCoord.stage, {
        level: parsedLevel,
        note: editNote,
        evidence_refs: refs,
      });
      setEditing(false);
      onRefresh();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : '保存成熟度确认失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="page-surface" aria-label="成熟度矩阵">
      <div className="surface-toolbar">
        <div>
          <h2 style={{ fontSize: '16px', fontWeight: 700 }}>
            材料领域 × 工艺环节 成熟度矩阵
          </h2>
          {/* UI-SPEC §6.3: seed_demo notice written once above matrix */}
          <p className="meta-text" data-testid="maturity-seed-notice">
            当前等级均为演示种子（seed_demo），未经负责人确认；点击单元格在右侧查看详情与对应图谱节点。
          </p>
        </div>
        <button type="button" onClick={onRefresh}>
          刷新矩阵
        </button>
      </div>

      <div className="maturity-layout">
        {/* Left: Compact 3x4 Matrix + 1-line Legend */}
        <div className="maturity-matrix-pane">
          <div className="matrix-table-wrap">
            <table className="matrix-table" data-testid="maturity-matrix">
              <thead>
                <tr>
                  <th style={{ minWidth: '120px' }}>领域</th>
                  {matrix.cols.map((col) => (
                    <th key={col.id} style={{ minWidth: '140px' }}>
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
                      <div className="meta-text">{row.id}</div>
                    </td>
                    {matrix.cols.map((col) => {
                      const cell: MaturityCell | undefined = matrix.cells?.[row.id]?.[col.id];
                      const lvl = cell?.level ?? null;
                      const isEmpty = lvl === 0 || lvl === null;
                      const levelClass = lvl !== null ? `level-${lvl}` : 'level-0';
                      const swatchClass = lvl !== null ? `l${lvl}` : 'l0';
                      const labelText =
                        lvl !== null
                          ? CONCISE_LEVEL_NAMES[lvl] ?? `L${lvl}`
                          : 'L0 尚无本体';
                      const isSelected =
                        resolvedCoord.domainId === row.id && resolvedCoord.stage === col.id;
                      const hoverNote =
                        cell?.note ||
                        (isEmpty ? `${row.label} · ${col.label}：当前尚无正式本体` : '');
                      return (
                        <td key={col.id}>
                          <button
                            type="button"
                            data-testid={`maturity-cell-${row.id}-${col.id}`}
                            title={hoverNote || undefined}
                            aria-pressed={isSelected}
                            className={`matrix-cell-btn ${levelClass} ${
                              isSelected ? 'is-selected' : ''
                            }`}
                            onClick={() =>
                              setActiveCoord({ domainId: row.id, stage: col.id })
                            }
                          >
                            <span className={`level-swatch ${swatchClass}`} />
                            <span>{labelText}</span>
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* UI-SPEC §6.3: 1-line legend + empty-demo note placed calmly in legend */}
          <div className="maturity-legend">
            <span>0 空（尚无本体）</span>
            <span>/</span>
            <span>1 草案</span>
            <span>/</span>
            <span>2 可审</span>
            <span>/</span>
            <span>3 项目回流</span>
            {matrix.empty_demo_note && (
              <span data-testid="maturity-empty-demo-legend">
                · {matrix.empty_demo_note}
              </span>
            )}
          </div>
        </div>

        {/* Right: Selected Cell Details + "在图谱中查看" */}
        <aside
          className="maturity-detail-pane"
          data-testid="maturity-cell-detail"
          aria-label="成熟度单元格详情"
        >
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <div>
              <h3 style={{ fontSize: '15px', fontWeight: 700 }}>
                {activeRow?.label ?? resolvedCoord.domainId} ·{' '}
                {activeCol?.label ?? resolvedCoord.stage}
              </h3>
              <span className="meta-text">
                {activeCell?.level !== null && activeCell?.level !== undefined
                  ? CONCISE_LEVEL_NAMES[activeCell.level] ?? `L${activeCell.level}`
                  : 'L0 尚无本体'}
              </span>
            </div>
            <button
              type="button"
              className="btn-primary"
              data-testid="btn-maturity-view-in-atlas"
              onClick={() =>
                onViewInAtlas(resolvedCoord.domainId, resolvedCoord.stage)
              }
            >
              在图谱中查看
            </button>
          </div>

          <div className="detail-section">
            <span className="field-label">对应图谱节点数</span>
            <p>
              {activeStageNodeCount !== undefined
                ? `${activeStageNodeCount} 个映射到该环节的受控条目`
                : '正在统计…'}
            </p>
          </div>

          <div className="detail-section">
            <span className="field-label">评级来源与确认人</span>
            <div className="row-wrap">
              <span className="tag">
                {SOURCE_KIND_LABELS[activeCell?.source_kind ?? 'seed_demo'] ??
                  activeCell?.source_kind ??
                  'seed_demo'}
              </span>
              {activeCell?.updated_by && (
                <span className="meta-text">确认人：{activeCell.updated_by}</span>
              )}
            </div>
            <p className="meta-text" style={{ color: 'var(--text-primary)' }}>
              {activeCell?.note ||
                (activeCell?.level === 0
                  ? '空态演示单元：尚无正式覆盖条目。'
                  : '暂无附加评估说明。')}
            </p>
          </div>

          <div className="detail-section">
            <span className="field-label">证据引用</span>
            {activeCell?.evidence_refs && activeCell.evidence_refs.length > 0 ? (
              <p className="code-id wrap-anywhere">
                {activeCell.evidence_refs.join(', ')}
              </p>
            ) : (
              <p className="meta-text">暂无登记证据引用（当前为演示种子或待核实）。</p>
            )}
          </div>

          <div className="detail-section">
            <div>
              <button
                type="button"
                data-testid="btn-edit-maturity-cell"
                onClick={() => (editing ? setEditing(false) : startEdit())}
              >
                {editing ? '取消评级' : '确认成熟度等级'}
              </button>
            </div>

            {editing && (
              <form className="subtle-region form-grid" onSubmit={handleSave}>
                <div className="field-group">
                  <label className="field-label">成熟度等级</label>
                  <select
                    value={editLevel}
                    onChange={(e) => setEditLevel(e.target.value)}
                  >
                    <option value="0">0 级 · 空 / 尚无本体</option>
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
                    placeholder="填写评估依据与覆盖范围"
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">证据编码或来源（逗号分隔）*</label>
                  <input
                    type="text"
                    required
                    value={editRefs}
                    onChange={(e) => setEditRefs(e.target.value)}
                    placeholder="如 S0, E28ec1092f3"
                  />
                </div>
                {saveError && (
                  <p className="meta-text" style={{ color: 'var(--danger)' }}>
                    {saveError}
                  </p>
                )}
                <div className="row-wrap">
                  <button type="submit" disabled={saving}>
                    {saving ? '正在保存…' : '保存确认'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
};
