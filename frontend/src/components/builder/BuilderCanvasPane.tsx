import React, { useEffect, useMemo, useState } from 'react';
import type {
  ExtractionSessionDetail,
  ExtractionSessionPrivateDraft,
  LiteratureOpenRequest,
  PatchEntry,
} from '../../types/ontology';
import { DraftDiffGraph } from '../DraftDiffGraph';
import {
  KIND_LABELS,
  type DependencyConflictState,
  extractEmpiricalAnchors,
} from '../termHelpers';
import { BuilderGraphModal } from './BuilderGraphModal';
import { BuilderLayeredReviewTable } from './BuilderLayeredReviewTable';
import { BuilderQuoteButton } from './BuilderQuoteButton';
import { SESSION_STATUS_LABELS } from './BuilderSessionSidebar';
import {
  buildBuilderTreeHierarchy,
  getDefaultReviewTarget,
  type BuilderReviewTarget,
} from './builderTreeHierarchy';

export type BuilderSubmitConflictState = DependencyConflictState;

interface BuilderCanvasPaneProps {
  activeSession: ExtractionSessionDetail | null;
  privateDraft: ExtractionSessionPrivateDraft | null;
  canvasTab: 'graph' | 'terms' | 'materials';
  addedEntries: PatchEntry[];
  selectedAddedCount: number;
  excludedSet: Set<string>;
  isSubmitPrimary: boolean;
  submittingDraft: boolean;
  runningTurn: boolean;
  submitConflict: BuilderSubmitConflictState | null;
  hasOpenLiteratureDrawer?: boolean;
  onChangeCanvasTab: (tab: 'graph' | 'terms' | 'materials') => void;
  onSubmitForAudit: () => void;
  onOpenSubmittedDraft: (opts: {
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  }) => void;
  onToggleExcludedCode: (code: string, includeTerm: boolean) => void;
  onResetExcludedCodes: () => void;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
}

export const BuilderCanvasPane: React.FC<BuilderCanvasPaneProps> = ({
  activeSession,
  privateDraft,
  canvasTab,
  addedEntries,
  selectedAddedCount,
  excludedSet,
  isSubmitPrimary,
  submittingDraft,
  runningTurn,
  submitConflict,
  hasOpenLiteratureDrawer = false,
  onChangeCanvasTab,
  onSubmitForAudit,
  onOpenSubmittedDraft,
  onToggleExcludedCode,
  onResetExcludedCodes,
  onOpenLiterature,
}) => {
  const hierarchy = useMemo(
    () => buildBuilderTreeHierarchy(privateDraft),
    [privateDraft],
  );

  const [termsViewMode, setTermsViewMode] = useState<'layered' | 'flat'>('layered');
  const [reviewTarget, setReviewTarget] = useState<BuilderReviewTarget>(() =>
    getDefaultReviewTarget(hierarchy),
  );
  const [graphDepthFilter, setGraphDepthFilter] = useState<number | null>(null);
  const [graphModalOpen, setGraphModalOpen] = useState(false);

  // Reset per-session drilldown & modal state when switching sessions
  useEffect(() => {
    setTermsViewMode('layered');
    setReviewTarget(getDefaultReviewTarget(hierarchy));
    setGraphDepthFilter(null);
    setGraphModalOpen(false);
  }, [activeSession?.session_id]);

  // Keep entity target valid when draft levels update
  useEffect(() => {
    if (!hierarchy) return;
    if (reviewTarget.section === 'entity') {
      const exists = hierarchy.levels.some((l) => l.depth === reviewTarget.depth);
      if (!exists) {
        setReviewTarget(getDefaultReviewTarget(hierarchy));
      } else if (
        reviewTarget.parentFilterCode &&
        !hierarchy.entityByCode.has(reviewTarget.parentFilterCode)
      ) {
        setReviewTarget({
          section: 'entity',
          depth: reviewTarget.depth,
          parentFilterCode: null,
        });
      }
    }
    if (
      graphDepthFilter !== null &&
      !hierarchy.levels.some((l) => l.depth === graphDepthFilter)
    ) {
      setGraphDepthFilter(null);
    }
  }, [hierarchy, reviewTarget, graphDepthFilter]);

  const jumpToLayeredReview = (target: BuilderReviewTarget) => {
    setTermsViewMode('layered');
    setReviewTarget(target);
    onChangeCanvasTab('terms');
  };

  const g11Issues = privateDraft?.auto_review?.issues ?? [];

  return (
    <aside
      className="builder-canvas-pane"
      data-testid="builder-outcome-canvas"
      aria-label="建本体实时成果工作台"
    >
      <div className="builder-canvas-header">
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <div className="row-wrap">
            <strong>实时成果工作台</strong>
            <span
              className={`tag ${
                activeSession?.status === 'submitted'
                  ? 'tag-success'
                  : privateDraft
                    ? 'tag-selected'
                    : ''
              }`}
              data-testid="builder-session-status-badge"
            >
              {activeSession
                ? SESSION_STATUS_LABELS[activeSession.status] ?? activeSession.status
                : '未启动'}
            </span>
          </div>

          {activeSession?.status === 'submitted' &&
          activeSession.submitted_draft_id ? (
            <button
              type="button"
              data-testid="btn-goto-submitted-draft"
              onClick={() =>
                onOpenSubmittedDraft({
                  domainId: activeSession.domain_id,
                  domainName: activeSession.domain_name || activeSession.domain_id,
                  headVersion: activeSession.baseline_version || '0.0.0',
                  draftId: activeSession.submitted_draft_id!,
                })
              }
            >
              已提交 · 前往变更与发版审定
            </button>
          ) : privateDraft ? (
            <button
              type="button"
              className={isSubmitPrimary ? 'btn-primary' : ''}
              data-testid="btn-submit-session-draft"
              disabled={submittingDraft || runningTurn || selectedAddedCount === 0}
              onClick={onSubmitForAudit}
            >
              {submittingDraft ? '校验并提交中…' : '提交为待审草稿'}
            </button>
          ) : null}
        </div>

        {submitConflict && (
          <div
            className="banner banner-error stack-sm"
            data-testid="builder-submit-conflict-banner"
            role="alert"
          >
            <strong>G01–G10 悬空依赖门禁拦截（422）</strong>
            <span className="wrap-anywhere">{submitConflict.message}</span>
            {submitConflict.dependencies.length > 0 && (
              <div className="stack-sm">
                {submitConflict.dependencies.map((dep, idx) => (
                  <span key={idx} className="meta-text code-id wrap-anywhere">
                    [{dep.rule_id || 'G04'}] {dep.code} 依赖 {dep.depends_on || '已取消项'}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        <div className="submode-tabs" role="tablist" aria-label="成果工作台视图">
          <button
            type="button"
            role="tab"
            data-testid="builder-tab-graph"
            aria-selected={canvasTab === 'graph'}
            className={canvasTab === 'graph' ? 'is-selected' : ''}
            onClick={() => onChangeCanvasTab('graph')}
          >
            图谱预览
          </button>
          <button
            type="button"
            role="tab"
            data-testid="builder-tab-terms"
            aria-selected={canvasTab === 'terms'}
            className={canvasTab === 'terms' ? 'is-selected' : ''}
            onClick={() => onChangeCanvasTab('terms')}
          >
            词项与复核 ({addedEntries.length})
          </button>
          <button
            type="button"
            role="tab"
            data-testid="builder-tab-materials"
            aria-selected={canvasTab === 'materials'}
            className={canvasTab === 'materials' ? 'is-selected' : ''}
            onClick={() => onChangeCanvasTab('materials')}
          >
            文献材料 ({activeSession?.materials?.length ?? 0})
          </button>
        </div>
      </div>

      <div className="builder-canvas-body">
        {canvasTab === 'graph' && (
          <div className="stack-md">
            {!privateDraft ? (
              <p className="meta-text">
                确认选文并执行建本体后，此处将实时渲染会话私有草稿的增量红绿高亮图谱（或冷启动完整类树）与层级统计。
              </p>
            ) : (
              <>
                <div
                  className="subtle-region stack-sm"
                  data-testid="builder-tree-summary"
                >
                  <div
                    className="row-wrap"
                    style={{ justifyContent: 'space-between' }}
                  >
                    <strong>类树层级与规模摘要</strong>
                    <span className="tag tag-success">
                      已选新增 +{selectedAddedCount} / {addedEntries.length} 项
                    </span>
                  </div>
                  <div
                    className="row-wrap meta-text"
                    style={{ justifyContent: 'space-between' }}
                  >
                    <div className="row-wrap">
                      <span>根树 {privateDraft.tree_summary.root_count} 棵</span>
                      <span>·</span>
                      <span>均深 {privateDraft.tree_summary.avg_depth}</span>
                      <span>·</span>
                      <span>最大深度 {privateDraft.tree_summary.max_depth}</span>
                    </div>
                    <span className="summary-click-hint">
                      点任意层级或类别直达逐层审核表
                    </span>
                  </div>

                  {/* Clickable L1..Ln Depth Capsules -> Jump straight to Terms & Layered Review Table */}
                  <div
                    className="row-wrap"
                    role="group"
                    aria-label="点击层级跳转逐层审核表"
                  >
                    {privateDraft.tree_summary.depth_distribution.map((d) => {
                      const isTargetLevel =
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'entity' &&
                        reviewTarget.depth === d.depth;
                      return (
                        <button
                          key={d.depth}
                          type="button"
                          className={`summary-jump-pill ${isTargetLevel ? 'is-selected' : ''}`}
                          data-testid={`btn-summary-level-${d.depth}`}
                          aria-pressed={isTargetLevel}
                          title={`点击查看 L${d.depth} 层级审核表（共 ${d.count} 个实体）`}
                          onClick={() =>
                            jumpToLayeredReview({
                              section: 'entity',
                              depth: d.depth,
                              parentFilterCode: null,
                            })
                          }
                        >
                          L{d.depth}: {d.count}
                        </button>
                      );
                    })}
                  </div>

                  {/* Clickable Entity / Relation / Attribute / Parameter Capsules */}
                  <div
                    className="row-wrap"
                    role="group"
                    aria-label="点击词项类别跳转逐层审核表"
                  >
                    <button
                      type="button"
                      className={`summary-jump-pill is-kind ${
                        termsViewMode === 'layered' && reviewTarget.section === 'entity'
                          ? 'is-selected'
                          : ''
                      }`}
                      data-testid="btn-summary-kind-entity"
                      aria-pressed={
                        termsViewMode === 'layered' && reviewTarget.section === 'entity'
                      }
                      title="点击从 L1 顶层根类开始逐层审核全部实体"
                      onClick={() =>
                        jumpToLayeredReview({
                          section: 'entity',
                          depth: hierarchy?.levels[0]?.depth ?? 1,
                          parentFilterCode: null,
                        })
                      }
                    >
                      实体 {privateDraft.tree_summary.entity_count}
                    </button>
                    <button
                      type="button"
                      className={`summary-jump-pill is-kind ${
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'kind' &&
                        reviewTarget.kind === 'relation'
                          ? 'is-selected'
                          : ''
                      }`}
                      data-testid="btn-summary-kind-relation"
                      aria-pressed={
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'kind' &&
                        reviewTarget.kind === 'relation'
                      }
                      title="点击逐项审核关系类（源实体 → 目标实体）"
                      onClick={() =>
                        jumpToLayeredReview({ section: 'kind', kind: 'relation' })
                      }
                    >
                      关系 {privateDraft.tree_summary.relation_count}
                    </button>
                    <button
                      type="button"
                      className={`summary-jump-pill is-kind ${
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'kind' &&
                        reviewTarget.kind === 'attribute'
                          ? 'is-selected'
                          : ''
                      }`}
                      data-testid="btn-summary-kind-attribute"
                      aria-pressed={
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'kind' &&
                        reviewTarget.kind === 'attribute'
                      }
                      title="点击逐项审核数据属性及其归属实体层级"
                      onClick={() =>
                        jumpToLayeredReview({ section: 'kind', kind: 'attribute' })
                      }
                    >
                      属性 {privateDraft.tree_summary.property_count}
                    </button>
                    <button
                      type="button"
                      className={`summary-jump-pill is-kind ${
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'kind' &&
                        reviewTarget.kind === 'parameter'
                          ? 'is-selected'
                          : ''
                      }`}
                      data-testid="btn-summary-kind-parameter"
                      aria-pressed={
                        termsViewMode === 'layered' &&
                        reviewTarget.section === 'kind' &&
                        reviewTarget.kind === 'parameter'
                      }
                      title="点击逐项审核参数指标与物理单位"
                      onClick={() =>
                        jumpToLayeredReview({ section: 'kind', kind: 'parameter' })
                      }
                    >
                      指标 {privateDraft.tree_summary.parameter_count}
                    </button>
                  </div>
                </div>

                {/* Graph Preview Layer Highlight Filter Bar + Fullscreen Modal Entry */}
                <div className="builder-graph-stage stack-xs">
                  <div
                    className="builder-graph-toolbar"
                    data-testid="builder-graph-toolbar"
                  >
                    <div
                      className="row-wrap"
                      role="group"
                      aria-label="图谱预览按层高亮筛选"
                    >
                      <button
                        type="button"
                        className={`btn-compact ${
                          graphDepthFilter === null ? 'is-selected' : ''
                        }`}
                        data-testid="btn-graph-highlight-all"
                        aria-pressed={graphDepthFilter === null}
                        onClick={() => setGraphDepthFilter(null)}
                      >
                        全部
                      </button>
                      {privateDraft.tree_summary.depth_distribution.map((d) => {
                        const active = graphDepthFilter === d.depth;
                        return (
                          <button
                            key={d.depth}
                            type="button"
                            className={`btn-compact ${active ? 'is-selected' : ''}`}
                            data-testid={`btn-graph-highlight-${d.depth}`}
                            aria-pressed={active}
                            title={`在当前图谱中高亮 L${d.depth} 层级节点`}
                            onClick={() =>
                              setGraphDepthFilter(active ? null : d.depth)
                            }
                          >
                            L{d.depth}
                          </button>
                        );
                      })}
                    </div>

                    <button
                      type="button"
                      className="btn-compact builder-expand-graph-btn"
                      data-testid="btn-expand-builder-graph"
                      onClick={() => setGraphModalOpen(true)}
                      title="打开宽屏交互图谱与逐层审核弹窗"
                    >
                      大图展开
                    </button>
                  </div>

                  <DraftDiffGraph
                    testId="builder-graph-canvas"
                    mergedBundle={privateDraft.merged_bundle}
                    patchEntries={privateDraft.patch.entries}
                    excludedCodes={excludedSet}
                    height={320}
                    includeFullHierarchy
                    entityDepthByCode={hierarchy?.entityDepthByCode}
                    highlightDepth={graphDepthFilter}
                  />
                </div>
              </>
            )}
          </div>
        )}

        {canvasTab === 'terms' && (
          <div className="stack-md">
            {!privateDraft ? (
              <p className="meta-text">
                尚未生成草稿词项。确认选文开抽后将在此展示 G01–G10 门禁、G11 独立复核结论、逐层审核表与可点读原文引句。
              </p>
            ) : (
              <>
                <div
                  className="subtle-region stack-sm"
                  data-testid="builder-gate-summary"
                >
                  <div
                    className="row-wrap"
                    style={{ justifyContent: 'space-between' }}
                  >
                    <strong>结构与逐字引句门禁 (G01–G10)</strong>
                    <span
                      className={`tag ${
                        privateDraft.gate_report.passed
                          ? 'tag-success'
                          : 'tag-error'
                      }`}
                    >
                      {privateDraft.gate_report.passed
                        ? '门禁通过'
                        : `${privateDraft.gate_report.error_count} 项错误`}
                    </span>
                  </div>
                  {(privateDraft.gate_report.errors?.length ?? 0) > 0 && (
                    <div className="stack-sm">
                      {privateDraft.gate_report.errors.map((errItem, eIdx) => (
                        <p key={eIdx} className="meta-text wrap-anywhere">
                          错误 [{errItem.rule_id}]{' '}
                          {errItem.code ? `${errItem.code}: ` : ''}
                          {errItem.message}
                        </p>
                      ))}
                    </div>
                  )}
                  {(privateDraft.gate_report.warnings?.length ?? 0) > 0 && (
                    <div className="stack-sm">
                      {privateDraft.gate_report.warnings.map((warnItem, wIdx) => (
                        <p key={wIdx} className="meta-text wrap-anywhere">
                          提示 [{warnItem.rule_id}]{' '}
                          {warnItem.code ? `${warnItem.code}: ` : ''}
                          {warnItem.message}
                        </p>
                      ))}
                    </div>
                  )}
                  {privateDraft.auto_review && (
                    <div
                      className="stack-xs"
                      data-testid="builder-g11-summary"
                    >
                      <div className="row-wrap">
                        <span className="tag">G11 ontology-auto-review-v1</span>
                        <span
                          className={`tag ${
                            privateDraft.auto_review.approved
                              ? 'tag-success'
                              : 'tag-warning'
                          }`}
                        >
                          {privateDraft.auto_review.approved
                            ? '独立复核通过'
                            : `附有复核建议 (${g11Issues.length})`}
                        </span>
                      </div>
                      {privateDraft.auto_review.reason && (
                        <p className="meta-text wrap-anywhere">
                          {privateDraft.auto_review.reason}
                        </p>
                      )}
                      {g11Issues.length > 0 &&
                        (g11Issues.length <= 2 ? (
                          g11Issues.map((iss, idx) => (
                            <p key={idx} className="meta-text wrap-anywhere">
                              建议：{iss}
                            </p>
                          ))
                        ) : (
                          <details className="builder-g11-details">
                            <summary className="meta-text">
                              查看全部 {g11Issues.length} 条 G11 独立复核建议（各词项建议已同步标注至下方审核表）
                            </summary>
                            <div className="stack-xs builder-g11-issues-list">
                              {g11Issues.map((iss, idx) => (
                                <p key={idx} className="meta-text wrap-anywhere">
                                  建议：{iss}
                                </p>
                              ))}
                            </div>
                          </details>
                        ))}
                    </div>
                  )}
                </div>

                <div
                  className="row-wrap"
                  style={{ justifyContent: 'space-between' }}
                  data-testid="builder-term-selection-summary"
                >
                  <div className="row-wrap">
                    <strong>
                      新增词项勾选（已选 {selectedAddedCount} / 共 {addedEntries.length}{' '}
                      项）
                    </strong>
                    {excludedSet.size > 0 && (
                      <button
                        type="button"
                        className="btn-compact"
                        onClick={onResetExcludedCodes}
                      >
                        恢复全选
                      </button>
                    )}
                  </div>

                  <div
                    className="builder-view-segment"
                    role="group"
                    aria-label="词项与复核视图切换"
                  >
                    <button
                      type="button"
                      className={`btn-compact ${
                        termsViewMode === 'layered' ? 'is-selected' : ''
                      }`}
                      data-testid="btn-builder-terms-mode-layered"
                      aria-pressed={termsViewMode === 'layered'}
                      onClick={() => setTermsViewMode('layered')}
                    >
                      逐层审核
                    </button>
                    <button
                      type="button"
                      className={`btn-compact ${
                        termsViewMode === 'flat' ? 'is-selected' : ''
                      }`}
                      data-testid="btn-builder-terms-mode-flat"
                      aria-pressed={termsViewMode === 'flat'}
                      onClick={() => setTermsViewMode('flat')}
                    >
                      全部列表
                    </button>
                  </div>
                </div>

                {termsViewMode === 'layered' && hierarchy ? (
                  <BuilderLayeredReviewTable
                    activeSession={activeSession}
                    hierarchy={hierarchy}
                    excludedSet={excludedSet}
                    reviewTarget={reviewTarget}
                    onChangeReviewTarget={setReviewTarget}
                    onToggleExcludedCode={onToggleExcludedCode}
                    onOpenLiterature={onOpenLiterature}
                  />
                ) : (
                  <div className="stack-sm" data-testid="builder-flat-terms-list">
                    {addedEntries.map((entry) => {
                      const obj = (entry.after || {}) as Record<string, unknown>;
                      const checked = !excludedSet.has(entry.code);
                      const anchors = extractEmpiricalAnchors(obj);
                      return (
                        <div
                          key={entry.code}
                          className={`builder-term-card ${checked ? '' : 'is-excluded'}`}
                          data-testid={`builder-term-card-${entry.code}`}
                        >
                          <div
                            className="row-wrap"
                            style={{ justifyContent: 'space-between' }}
                          >
                            <label className="row-wrap" style={{ cursor: 'pointer' }}>
                              <input
                                type="checkbox"
                                data-testid={`chk-builder-term-${entry.code}`}
                                checked={checked}
                                disabled={activeSession?.status === 'submitted'}
                                onChange={(e) =>
                                  onToggleExcludedCode(entry.code, e.target.checked)
                                }
                              />
                              <strong>{String(obj.name || entry.code)}</strong>
                              <span className="code-id meta-text">{entry.code}</span>
                            </label>
                            <span className="tag">
                              {KIND_LABELS[entry.kind] ?? entry.kind}
                            </span>
                          </div>

                          {typeof obj.definition === 'string' && obj.definition && (
                            <p className="meta-text wrap-anywhere">{obj.definition}</p>
                          )}

                          <div className="row-wrap meta-text">
                            {typeof obj.parent === 'string' && obj.parent && (
                              <span>父类：{obj.parent}</span>
                            )}
                            {Array.isArray(obj.owners) && obj.owners.length > 0 && (
                              <span>归属：{(obj.owners as string[]).join(', ')}</span>
                            )}
                            {Array.isArray(obj.units) && obj.units.length > 0 && (
                              <span>单位：{(obj.units as string[]).join(' / ')}</span>
                            )}
                          </div>

                          {anchors.length > 0 &&
                            activeSession &&
                            anchors.map((anchor, qIdx) => (
                              <BuilderQuoteButton
                                key={`${anchor.source_id}-${qIdx}`}
                                code={entry.code}
                                domainId={activeSession.domain_id}
                                sessionId={activeSession.session_id}
                                anchor={anchor}
                                quoteIndex={qIdx}
                                maxChars={140}
                                onOpenLiterature={onOpenLiterature}
                              />
                            ))}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {canvasTab === 'materials' && (
          <div className="stack-sm" data-testid="builder-materials-list">
            {!activeSession || (activeSession.materials?.length ?? 0) === 0 ? (
              <p className="meta-text">
                本会话尚无已拉取全文或上传论文。可在左下角上传本地 PDF/XML，或在选文确认后由系统从学术白名单自动拉取开放全文。
              </p>
            ) : (
              activeSession.materials.map((mat) => (
                <div
                  key={mat.source_id}
                  className="subtle-region stack-sm"
                  data-testid={`builder-material-item-${mat.source_id}`}
                >
                  <div
                    className="row-wrap"
                    style={{ justifyContent: 'space-between' }}
                  >
                    <strong className="wrap-anywhere">{mat.title}</strong>
                    <span className="tag">{mat.format.toUpperCase()}</span>
                  </div>
                  <div className="row-wrap meta-text">
                    <span className="code-id">{mat.source_id}</span>
                    <span>·</span>
                    <span>{mat.block_count} 段</span>
                    <span>·</span>
                    <span>{mat.status_label}</span>
                  </div>
                  {mat.doi && (
                    <span className="meta-text code-id wrap-anywhere">
                      DOI: {mat.doi}
                    </span>
                  )}
                  <div className="row-wrap">
                    <button
                      type="button"
                      data-testid={`btn-builder-open-paper-${mat.source_id}`}
                      disabled={!mat.readable && !mat.has_pdf}
                      onClick={() =>
                        onOpenLiterature({
                          domainId: activeSession.domain_id || 'pending_cold_start',
                          sourceId: mat.source_id,
                          sessionId: activeSession.session_id,
                          initialTab: !mat.readable && mat.has_pdf ? 'pdf' : 'text',
                          fallbackTitle: mat.title,
                          fallbackDoi: mat.doi ?? null,
                        })
                      }
                    >
                      查原文
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {privateDraft && hierarchy && (
        <BuilderGraphModal
          open={graphModalOpen}
          activeSession={activeSession}
          privateDraft={privateDraft}
          hierarchy={hierarchy}
          addedEntries={addedEntries}
          selectedAddedCount={selectedAddedCount}
          excludedSet={excludedSet}
          highlightDepth={graphDepthFilter}
          reviewTarget={reviewTarget}
          hasOpenLiteratureDrawer={hasOpenLiteratureDrawer}
          onClose={() => setGraphModalOpen(false)}
          onChangeHighlightDepth={setGraphDepthFilter}
          onChangeReviewTarget={setReviewTarget}
          onToggleExcludedCode={onToggleExcludedCode}
          onOpenLiterature={onOpenLiterature}
        />
      )}
    </aside>
  );
};
