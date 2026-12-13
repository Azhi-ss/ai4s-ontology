import React from 'react';
import type {
  ExcludedDependencyItem,
  ExtractionSessionDetail,
  ExtractionSessionPrivateDraft,
  LiteratureOpenRequest,
  PatchEntry,
} from '../../types/ontology';
import { DraftDiffGraph } from '../DraftDiffGraph';
import { KIND_LABELS, extractEmpiricalAnchors } from '../termHelpers';
import { SESSION_STATUS_LABELS } from './BuilderSessionSidebar';

export interface BuilderSubmitConflictState {
  message: string;
  excludedCodes: string[];
  affectedCodes: string[];
  dependencies: ExcludedDependencyItem[];
}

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
  onChangeCanvasTab,
  onSubmitForAudit,
  onOpenSubmittedDraft,
  onToggleExcludedCode,
  onResetExcludedCodes,
  onOpenLiterature,
}) => {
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
                  <div className="row-wrap meta-text">
                    <span>根树 {privateDraft.tree_summary.root_count} 棵</span>
                    <span>·</span>
                    <span>均深 {privateDraft.tree_summary.avg_depth}</span>
                    <span>·</span>
                    <span>最大深度 {privateDraft.tree_summary.max_depth}</span>
                  </div>
                  <div className="row-wrap">
                    {privateDraft.tree_summary.depth_distribution.map((d) => (
                      <span key={d.depth} className="tag">
                        L{d.depth}: {d.count}
                      </span>
                    ))}
                  </div>
                  <div className="row-wrap meta-text">
                    <span>实体 {privateDraft.tree_summary.entity_count}</span>
                    <span>·</span>
                    <span>关系 {privateDraft.tree_summary.relation_count}</span>
                    <span>·</span>
                    <span>属性 {privateDraft.tree_summary.property_count}</span>
                    <span>·</span>
                    <span>指标 {privateDraft.tree_summary.parameter_count}</span>
                  </div>
                </div>

                <DraftDiffGraph
                  testId="builder-graph-canvas"
                  mergedBundle={privateDraft.merged_bundle}
                  patchEntries={privateDraft.patch.entries}
                  excludedCodes={excludedSet}
                  height={320}
                />
              </>
            )}
          </div>
        )}

        {canvasTab === 'terms' && (
          <div className="stack-md">
            {!privateDraft ? (
              <p className="meta-text">
                尚未生成草稿词项。确认选文开抽后将在此展示 G01–G10 门禁、G11 独立复核结论、逐项勾选框与可点读原文引句。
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
                      className="stack-sm"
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
                            : '附有复核建议'}
                        </span>
                      </div>
                      {privateDraft.auto_review.reason && (
                        <p className="meta-text wrap-anywhere">
                          {privateDraft.auto_review.reason}
                        </p>
                      )}
                      {(privateDraft.auto_review.issues ?? []).map((iss, idx) => (
                        <p key={idx} className="meta-text wrap-anywhere">
                          建议：{iss}
                        </p>
                      ))}
                    </div>
                  )}
                </div>

                <div
                  className="row-wrap"
                  style={{ justifyContent: 'space-between' }}
                  data-testid="builder-term-selection-summary"
                >
                  <strong>
                    新增词项勾选（已选 {selectedAddedCount} / 共 {addedEntries.length}{' '}
                    项）
                  </strong>
                  {excludedSet.size > 0 && (
                    <button type="button" onClick={onResetExcludedCodes}>
                      恢复全选
                    </button>
                  )}
                </div>

                <div className="stack-sm">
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
                            <button
                              key={`${anchor.source_id}-${qIdx}`}
                              type="button"
                              className="builder-quote-btn"
                              data-testid={
                                qIdx === 0
                                  ? `btn-builder-quote-${entry.code}`
                                  : `btn-builder-quote-${entry.code}-${qIdx}`
                              }
                              onClick={() =>
                                onOpenLiterature({
                                  domainId:
                                    activeSession.domain_id || 'pending_cold_start',
                                  sourceId: anchor.source_id,
                                  sessionId: activeSession.session_id,
                                  location: anchor.location,
                                  quote: anchor.quote,
                                  quoteKind: anchor.quote_kind,
                                })
                              }
                            >
                              <span className="meta-text">
                                原文引句 ({anchor.source_id}
                                {anchor.location ? ` · ${anchor.location}` : ''})：
                              </span>
                              <span className="wrap-anywhere">
                                “{anchor.quote.slice(0, 140)}
                                {anchor.quote.length > 140 ? '…' : ''}”
                              </span>
                            </button>
                          ))}
                      </div>
                    );
                  })}
                </div>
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
    </aside>
  );
};
