import React, { useEffect, useMemo, useState } from 'react';
import type {
  ExtractionSessionDetail,
  ExtractionSessionPrivateDraft,
  LiteratureOpenRequest,
  PatchEntry,
} from '../../types/ontology';
import { DraftDiffGraph } from '../DraftDiffGraph';
import { BuilderLayeredReviewTable } from './BuilderLayeredReviewTable';
import { BuilderQuoteButton } from './BuilderQuoteButton';
import type {
  BuilderReviewTarget,
  BuilderTreeHierarchyModel,
  EntityHierarchyRow,
  NonEntityReviewRow,
} from './builderTreeHierarchy';

interface BuilderGraphModalProps {
  open: boolean;
  activeSession: ExtractionSessionDetail | null;
  privateDraft: ExtractionSessionPrivateDraft;
  hierarchy: BuilderTreeHierarchyModel;
  addedEntries: PatchEntry[];
  selectedAddedCount: number;
  excludedSet: Set<string>;
  highlightDepth: number | null;
  reviewTarget: BuilderReviewTarget;
  hasOpenLiteratureDrawer: boolean;
  onClose: () => void;
  onChangeHighlightDepth: (depth: number | null) => void;
  onChangeReviewTarget: (target: BuilderReviewTarget) => void;
  onToggleExcludedCode: (code: string, includeTerm: boolean) => void;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
}

export const BuilderGraphModal: React.FC<BuilderGraphModalProps> = ({
  open,
  activeSession,
  privateDraft,
  hierarchy,
  addedEntries,
  selectedAddedCount,
  excludedSet,
  highlightDepth,
  reviewTarget,
  hasOpenLiteratureDrawer,
  onClose,
  onChangeHighlightDepth,
  onChangeReviewTarget,
  onToggleExcludedCode,
  onOpenLiterature,
}) => {
  const [modalView, setModalView] = useState<'graph' | 'table'>('graph');
  const [showAllLabels, setShowAllLabels] = useState(false);
  const [selectedNodeCode, setSelectedNodeCode] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setModalView('graph');
  }, [open]);

  // Default selected node to first non-excluded root or first entity of highlighted depth
  useEffect(() => {
    if (!open) return;
    if (highlightDepth !== null) {
      const bucket = hierarchy.levels.find((l) => l.depth === highlightDepth);
      const firstVisible = bucket?.rows.find((r) => !excludedSet.has(r.code)) ?? bucket?.rows[0];
      if (firstVisible) {
        const currentEntity = selectedNodeCode
          ? hierarchy.entityByCode.get(selectedNodeCode)
          : null;
        if (!currentEntity || currentEntity.depth !== highlightDepth) {
          setSelectedNodeCode(firstVisible.code);
        }
        return;
      }
    }
    if (!selectedNodeCode) {
      const firstRoot =
        hierarchy.levels[0]?.rows.find((r) => !excludedSet.has(r.code))?.code ??
        hierarchy.levels[0]?.rows[0]?.code ??
        addedEntries[0]?.code ??
        null;
      setSelectedNodeCode(firstRoot);
    }
  }, [open, highlightDepth, hierarchy, addedEntries, excludedSet, selectedNodeCode]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !hasOpenLiteratureDrawer) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, hasOpenLiteratureDrawer, onClose]);

  const inspectedNode = useMemo(():
    | { kind: 'entity'; row: EntityHierarchyRow }
    | { kind: 'non_entity'; row: NonEntityReviewRow }
    | null => {
    if (!selectedNodeCode) return null;
    const ent = hierarchy.entityByCode.get(selectedNodeCode);
    if (ent) return { kind: 'entity', row: ent };
    const nonEnt = hierarchy.nonEntityByCode.get(selectedNodeCode);
    if (nonEnt) return { kind: 'non_entity', row: nonEnt };
    return null;
  }, [selectedNodeCode, hierarchy]);

  if (!open) return null;

  const domainLabel =
    activeSession?.domain_name ||
    privateDraft.merged_bundle.domain_name ||
    activeSession?.domain_id ||
    '当前领域草稿';

  return (
    <div
      className="modal-backdrop builder-wide-modal-backdrop"
      data-testid="builder-graph-modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="builder-wide-modal"
        data-testid="builder-graph-modal"
        role="dialog"
        aria-modal="true"
        aria-label="私有草稿大图与宽屏逐层审核"
      >
        {/* Top Modal Header */}
        <div className="builder-wide-modal-header">
          <div className="row-wrap">
            <strong>{domainLabel} · 草稿全景图与逐层审核</strong>
            <span className="tag tag-success">
              已选新增 +{selectedAddedCount} / {addedEntries.length} 项
            </span>
            <span className="meta-text">
              根树 {privateDraft.tree_summary.root_count} 棵 · 均深{' '}
              {privateDraft.tree_summary.avg_depth} · 最大深度 L
              {privateDraft.tree_summary.max_depth}
            </span>
          </div>

          <div className="row-wrap">
            <div
              className="builder-view-segment"
              role="group"
              aria-label="宽屏弹窗工作视图"
            >
              <button
                type="button"
                className={modalView === 'graph' ? 'is-selected' : ''}
                data-testid="btn-modal-view-graph"
                aria-pressed={modalView === 'graph'}
                onClick={() => setModalView('graph')}
              >
                交互图谱
              </button>
              <button
                type="button"
                className={modalView === 'table' ? 'is-selected' : ''}
                data-testid="btn-modal-view-table"
                aria-pressed={modalView === 'table'}
                onClick={() => setModalView('table')}
              >
                宽屏逐层审核表 ({addedEntries.length})
              </button>
            </div>

            <button
              type="button"
              data-testid="btn-close-builder-graph-modal"
              onClick={onClose}
            >
              关闭 (Esc)
            </button>
          </div>
        </div>

        {modalView === 'graph' ? (
          <>
            {/* Graph Layer Filter & Controls Toolbar */}
            <div className="builder-wide-modal-toolbar">
              <div
                className="row-wrap"
                role="group"
                aria-label="大图层级高亮筛选"
                data-testid="modal-graph-depth-filter-bar"
              >
                <span className="meta-text">按层高亮：</span>
                <button
                  type="button"
                  className={`btn-compact ${highlightDepth === null ? 'is-selected' : ''}`}
                  data-testid="btn-modal-depth-all"
                  aria-pressed={highlightDepth === null}
                  onClick={() => onChangeHighlightDepth(null)}
                >
                  全部
                </button>
                {privateDraft.tree_summary.depth_distribution.map((d) => {
                  const active = highlightDepth === d.depth;
                  return (
                    <button
                      key={d.depth}
                      type="button"
                      className={`btn-compact ${active ? 'is-selected' : ''}`}
                      data-testid={`btn-modal-depth-${d.depth}`}
                      aria-pressed={active}
                      onClick={() =>
                        onChangeHighlightDepth(active ? null : d.depth)
                      }
                    >
                      L{d.depth} ({d.count})
                    </button>
                  );
                })}
              </div>

              <div className="row-wrap">
                <div className="builder-graph-legend meta-text" aria-label="图例">
                  <span className="legend-item">
                    <i className="geom-dot is-entity" aria-hidden="true" />
                    实体
                  </span>
                  <span className="legend-item">
                    <i className="geom-dot is-relation" aria-hidden="true" />
                    关系
                  </span>
                  <span className="legend-item">
                    <i className="geom-dot is-attribute" aria-hidden="true" />
                    属性
                  </span>
                  <span className="legend-item">
                    <i className="geom-dot is-parameter" aria-hidden="true" />
                    指标
                  </span>
                </div>

                <label className="switch-label">
                  <input
                    type="checkbox"
                    data-testid="toggle-modal-show-all-labels"
                    checked={showAllLabels}
                    onChange={(e) => setShowAllLabels(e.target.checked)}
                  />
                  <span>显示全部标签</span>
                </label>
              </div>
            </div>

            {/* Split Stage: Wide Force Graph + Right Node Inspector */}
            <div className="builder-wide-modal-stage">
              <div className="builder-wide-graph-pane">
                <DraftDiffGraph
                  testId="builder-modal-graph-canvas"
                  mergedBundle={privateDraft.merged_bundle}
                  patchEntries={privateDraft.patch.entries}
                  excludedCodes={excludedSet}
                  fillHeight
                  expanded
                  includeFullHierarchy
                  entityDepthByCode={hierarchy.entityDepthByCode}
                  highlightDepth={highlightDepth}
                  showAllLabels={showAllLabels}
                  selectedCode={selectedNodeCode}
                  onSelectNode={setSelectedNodeCode}
                />
              </div>

              <aside
                className="builder-wide-inspector"
                data-testid="builder-modal-node-inspector"
                aria-label="节点详情与引文检视"
              >
                {!inspectedNode ? (
                  <p className="meta-text">
                    点击左侧画布任意节点，即可在此检视其定义、父类路径、直属下级与原文引句。
                  </p>
                ) : (
                  <div className="stack-sm">
                    <div className="row-wrap">
                      <span className="layered-level-badge">
                        {inspectedNode.kind === 'entity'
                          ? `L${inspectedNode.row.depth} 实体`
                          : hierarchy.categories[inspectedNode.row.kind].label}
                      </span>
                      {inspectedNode.row.origin === 'baseline' && (
                        <span className="tag">基线已有</span>
                      )}
                      {inspectedNode.row.origin === 'added' && (
                        <span className="tag tag-success">本次新增</span>
                      )}
                    </div>

                    <div className="stack-xs">
                      <strong>{inspectedNode.row.name}</strong>
                      <span className="code-id meta-text wrap-anywhere">
                        {inspectedNode.row.code}
                      </span>
                    </div>

                    {inspectedNode.row.definition && (
                      <p className="layered-def-text prose-measure wrap-anywhere">
                        {inspectedNode.row.definition}
                      </p>
                    )}

                    {inspectedNode.kind === 'entity' && (
                      <>
                        <div className="stack-xs">
                          <span className="field-label">所属父级路径</span>
                          {inspectedNode.row.ancestorChain.length === 0 ? (
                            <span className="meta-text">顶层根类（无上位父类）</span>
                          ) : (
                            <div className="row-wrap">
                              {inspectedNode.row.ancestorChain.map((anc, idx) => (
                                <React.Fragment key={anc.code}>
                                  {idx > 0 && <span className="meta-text">›</span>}
                                  <button
                                    type="button"
                                    className="btn-compact"
                                    onClick={() => setSelectedNodeCode(anc.code)}
                                  >
                                    L{anc.depth}: {anc.name}
                                  </button>
                                </React.Fragment>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="stack-xs">
                          <span className="field-label">
                            直属下级子类 ({inspectedNode.row.directChildren.length})
                          </span>
                          {inspectedNode.row.directChildren.length === 0 ? (
                            <span className="meta-text">无下级子类（叶子类）</span>
                          ) : (
                            <div className="row-wrap">
                              {inspectedNode.row.directChildren.map((ch) => (
                                <button
                                  key={ch.code}
                                  type="button"
                                  className="btn-compact"
                                  onClick={() => setSelectedNodeCode(ch.code)}
                                >
                                  L{ch.depth}: {ch.name}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      </>
                    )}

                    {inspectedNode.kind === 'non_entity' && (
                      <div className="stack-xs">
                        {inspectedNode.row.kind === 'relation' ? (
                          <>
                            <span className="field-label">关系端点（源 → 目标）</span>
                            <div className="row-wrap">
                              {inspectedNode.row.sources.map((s) => (
                                <button
                                  key={`s-${s.code}`}
                                  type="button"
                                  className="btn-compact"
                                  onClick={() => setSelectedNodeCode(s.code)}
                                >
                                  {s.name}
                                  {s.depth ? ` (L${s.depth})` : ''}
                                </button>
                              ))}
                              <span className="meta-text">→</span>
                              {inspectedNode.row.targets.map((t) => (
                                <button
                                  key={`t-${t.code}`}
                                  type="button"
                                  className="btn-compact"
                                  onClick={() => setSelectedNodeCode(t.code)}
                                >
                                  {t.name}
                                  {t.depth ? ` (L${t.depth})` : ''}
                                </button>
                              ))}
                            </div>
                          </>
                        ) : (
                          <>
                            <span className="field-label">归属实体与规格</span>
                            {inspectedNode.row.owners.length > 0 ? (
                              <div className="row-wrap">
                                {inspectedNode.row.owners.map((o) => (
                                  <button
                                    key={`o-${o.code}`}
                                    type="button"
                                    className="btn-compact"
                                    onClick={() => setSelectedNodeCode(o.code)}
                                  >
                                    {o.name}
                                    {o.depth ? ` (L${o.depth})` : ''}
                                  </button>
                                ))}
                              </div>
                            ) : (
                              <span className="meta-text">全局指标目录</span>
                            )}
                            {inspectedNode.row.datatype && (
                              <span className="meta-text">
                                数据类型：
                                <code className="code-id">
                                  {inspectedNode.row.datatype}
                                </code>
                              </span>
                            )}
                            {inspectedNode.row.units.length > 0 && (
                              <span className="meta-text">
                                物理单位：{inspectedNode.row.units.join(' / ')}
                              </span>
                            )}
                          </>
                        )}
                      </div>
                    )}

                    {inspectedNode.row.g11Notes.map((note, idx) => (
                      <div key={idx} className="layered-review-note is-warning">
                        <strong>G11 复核标注：</strong>
                        <span className="wrap-anywhere">{note}</span>
                      </div>
                    ))}

                    {inspectedNode.row.anchors.length > 0 && activeSession && (
                      <div className="stack-xs">
                        <span className="field-label">原文逐字引句</span>
                        {inspectedNode.row.anchors.map((anchor, qIdx) => (
                          <BuilderQuoteButton
                            key={`${anchor.source_id}-${qIdx}`}
                            code={inspectedNode.row.code}
                            domainId={activeSession.domain_id}
                            sessionId={activeSession.session_id}
                            anchor={anchor}
                            quoteIndex={qIdx}
                            maxChars={160}
                            testIdPrefix="btn-modal-quote"
                            onOpenLiterature={onOpenLiterature}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </aside>
            </div>
          </>
        ) : (
          <div className="builder-wide-modal-table-body">
            <BuilderLayeredReviewTable
              activeSession={activeSession}
              hierarchy={hierarchy}
              excludedSet={excludedSet}
              reviewTarget={reviewTarget}
              wideMode
              onChangeReviewTarget={onChangeReviewTarget}
              onToggleExcludedCode={onToggleExcludedCode}
              onOpenLiterature={onOpenLiterature}
            />
          </div>
        )}
      </div>
    </div>
  );
};
