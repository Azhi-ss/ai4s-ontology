import React from 'react';
import { getExportDraftHtmlUrl } from '../../api/client';
import type {
  AtlasModuleFilterId,
  AutoReviewReport,
  DraftDetailResponse,
  LiteratureOpenRequest,
  OntologyBundle,
  PatchEntry,
  RebaseConflict,
  TextToGraphSample,
} from '../../types/ontology';
import { AtlasCompactGraphStage } from '../atlas/AtlasCompactGraphStage';
import {
  DRAFT_STATUS_LABELS,
  OP_LABELS,
  SOURCE_MODE_LABELS,
  extractFirstEmpiricalAnchor,
  stripModulePrefix,
  summarizeTermObject,
} from '../termHelpers';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';

interface DraftGateAndDiffSectionProps {
  detail: DraftDetailResponse;
  domainId: string;
  activeDomainId: string;
  activeHeadVersion: string;
  actionBusy: string | null;
  isReleasedOrRejected: boolean;
  isRebasePrimary: boolean;
  rebaseConflicts: RebaseConflict[];
  textSamples: TextToGraphSample[];
  autoReviewReport: AutoReviewReport | null;
  openQuestions: string[];
  addedEntries: PatchEntry[];
  selectedAddedCount: number;
  excludedCodes: Set<string>;
  moduleFilter?: AtlasModuleFilterId;
  onToggleTermChecked: (code: string, checked: boolean) => void;
  onSelectAllAddedTerms: () => void;
  onRebase: () => void;
  onDeprecationDecisions: (decisions: Record<string, 'deprecate' | 'retain'>) => void;
  onOpenQaPaths: () => void;
  onPreviewDiffInAtlas?: (title: string, bundle: OntologyBundle, entries: PatchEntry[]) => void;
  onBackToBuilderSession?: (sessionId: string) => void;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
}

export const DraftGateAndDiffSection: React.FC<DraftGateAndDiffSectionProps> = ({
  detail,
  domainId,
  activeDomainId,
  activeHeadVersion,
  actionBusy,
  isReleasedOrRejected,
  isRebasePrimary,
  rebaseConflicts,
  textSamples,
  autoReviewReport,
  openQuestions,
  addedEntries,
  selectedAddedCount,
  excludedCodes,
  moduleFilter = 'all',
  onToggleTermChecked,
  onSelectAllAddedTerms,
  onRebase,
  onDeprecationDecisions,
  onOpenQaPaths,
  onPreviewDiffInAtlas,
  onBackToBuilderSession,
  onOpenLiterature,
}) => {
  const codeToModule = detail.code_to_module ?? {};
  const visiblePatchEntries =
    moduleFilter === 'all'
      ? detail.patch.entries
      : detail.patch.entries.filter((entry) => codeToModule[entry.code] === moduleFilter);

  return (
    <>
      {/* Stage 1: 草稿来源与说明 */}
      <section className="flow-stage" aria-label="草稿来源与说明">
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <div>
            <h3 style={{ fontSize: '16px', fontWeight: 700 }}>
              {stripModulePrefix(detail.draft.title) || detail.draft.title}
            </h3>
            <p
              className="meta-text wrap-anywhere"
              title={formatVersionTitle(detail.draft.baseline_version)}
            >
              来源：{SOURCE_MODE_LABELS[detail.draft.generation_mode] ?? detail.draft.generation_mode} ·
              标签 {detail.draft.draft_label} · 基线{' '}
              {formatDisplayVersion(detail.draft.baseline_version)} · 模式{' '}
              {detail.draft.import_mode}
            </p>
            <p className="meta-text code-id">{detail.draft.draft_id}</p>
          </div>
          <div className="row-wrap">
            {detail.draft.source_session_id && onBackToBuilderSession && (
              <button
                type="button"
                data-testid="btn-back-to-builder-session"
                onClick={() => onBackToBuilderSession(detail.draft.source_session_id!)}
              >
                回到原建本体对话
              </button>
            )}
            <a
              className="btn-link"
              data-testid="btn-export-draft-html"
              href={getExportDraftHtmlUrl(activeDomainId, detail.draft.draft_id)}
            >
              导出草稿离线 HTML
            </a>
            <span
              className={`tag ${
                detail.draft.status === 'approved_released'
                  ? 'tag-success'
                  : detail.draft.status === 'rejected'
                    ? 'tag-error'
                    : 'tag-selected'
              }`}
            >
              {DRAFT_STATUS_LABELS[detail.draft.status] ?? detail.draft.status}
            </span>
          </div>
        </div>

        {(detail.draft.generation_mode === 'existing_asset' ||
          detail.draft.degradation_notice ||
          textSamples.length > 0) && (
          <div className="subtle-region stack-sm" data-testid="lfp-demo-banner">
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <div className="row-wrap">
                <span className="tag tag-warning">
                  {detail.draft.degradation_notice || '现成资产展示／非本轮自动抽取'}
                </span>
                <span className="tag">
                  {detail.draft.draft_label} / {detail.draft.status}
                </span>
              </div>
              <button type="button" onClick={onOpenQaPaths}>
                在智能问答走查关系路径
              </button>
            </div>
            {detail.draft.topic_description && (
              <p className="prose-measure">
                {stripModulePrefix(detail.draft.topic_description)}
              </p>
            )}
            {textSamples.length > 0 && (
              <div className="stack-sm">
                <span className="field-label">
                  正文到图谱溯源片段 ({textSamples.length})
                </span>
                {textSamples.map((sample, sIdx) => (
                  <div key={`${sample.doi}-${sIdx}`} className="evidence-quote stack-sm">
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <span className="meta-text">DOI: {sample.doi}</span>
                      <span className="meta-text">位置：{sample.location}</span>
                    </div>
                    <p className="prose-measure">{sample.quote}</p>
                    {sample.triples.length > 0 && (
                      <div className="row-wrap">
                        {sample.triples.map((tri, tIdx) => (
                          <span key={tIdx} className="tag">
                            {tri.join(' — ')}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {detail.draft.generation_mode === 'online_extraction' &&
          detail.draft.topic_description && (
            <div className="subtle-region stack-sm">
              <span className="field-label">建模范围与议题摘要</span>
              <p className="prose-measure wrap-anywhere">
                {stripModulePrefix(detail.draft.topic_description)}
              </p>
            </div>
          )}

        {detail.draft.review_comment && (
          <div className="subtle-region">
            <span className="field-label">最近审阅记录</span>
            <p className="meta-text" style={{ color: 'var(--text-primary)' }}>
              {stripModulePrefix(detail.draft.review_comment)}
              {detail.draft.reviewed_by ? ` — ${detail.draft.reviewed_by}` : ''}
            </p>
          </div>
        )}

        <div
          className={`banner ${
            detail.is_stale_baseline ? 'banner-warning' : 'banner-subtle'
          }`}
        >
          <strong title={formatVersionTitle(activeHeadVersion)}>
            {detail.is_stale_baseline
              ? `基线落后：基于 ${formatDisplayVersion(detail.draft.baseline_version)}，当前最新 HEAD 为 ${formatDisplayVersion(activeHeadVersion)}`
              : `基线已对齐最新 HEAD (${formatDisplayVersion(activeHeadVersion)})`}
          </strong>
          <button
            type="button"
            className={isRebasePrimary ? 'btn-primary' : ''}
            data-testid="btn-rebase-draft"
            disabled={
              actionBusy !== null ||
              isReleasedOrRejected ||
              !detail.is_stale_baseline
            }
            onClick={onRebase}
          >
            {actionBusy === 'rebase' ? '正在变基…' : '自动变基到最新版'}
          </button>
        </div>

        {rebaseConflicts.length > 0 && (
          <div className="banner banner-error stack-sm">
            <strong>检测到变基冲突 ({rebaseConflicts.length})</strong>
            {rebaseConflicts.map((c, idx) => (
              <div key={idx} className="meta-text code-id wrap-anywhere">
                [{c.code}] {c.field}：{c.reason || '基线与头版本同时修改'}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Stage 2: 结构门禁结果 & G11 独立大模型复核报告 */}
      <section
        className="flow-stage"
        data-testid="structural-gate-report"
        aria-label="结构门禁结果"
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <strong>结构门禁校验</strong>
          <span
            className={`tag ${
              detail.gate_report.passed ? 'tag-success' : 'tag-error'
            }`}
          >
            {detail.gate_report.passed ? '门禁通过' : '门禁拦截'} · 错误{' '}
            {detail.gate_report.error_count} / 警告 {detail.gate_report.warning_count}
          </span>
        </div>

        {detail.gate_report.errors.map((err, idx) => (
          <div key={`err-${idx}`} className="banner banner-error">
            <span className="wrap-anywhere">
              <strong>
                [{err.rule_id}] {err.code || ''}
              </strong>{' '}
              {err.message}
            </span>
          </div>
        ))}

        {detail.gate_report.warnings.map((warn, idx) => (
          <div key={`warn-${idx}`} className="banner banner-warning">
            <span className="wrap-anywhere">
              <strong>
                [{warn.rule_id}] {warn.code || ''}
              </strong>{' '}
              {warn.message}
            </span>
          </div>
        ))}

        {detail.gate_report.errors.length === 0 &&
          detail.gate_report.warnings.length === 0 && (
            <p className="meta-text">
              十项结构门禁规则（G01–G10 契约容量、语法长度、历史锁定、引用闭合、继承无环、受控类型、证据逐字校验与软废弃隔离）全部通过。
            </p>
          )}

        {(autoReviewReport || openQuestions.length > 0) && (
          <div
            className="subtle-region stack-sm"
            data-testid="g11-auto-review-panel"
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <strong>G11 独立模型语义复核报告（ontology-auto-review-v1）</strong>
              {autoReviewReport && (
                <span
                  className={`tag ${
                    autoReviewReport.approved &&
                    !autoReviewReport.advisory_converged_after_max_rounds
                      ? 'tag-success'
                      : 'tag-warning'
                  }`}
                >
                  {autoReviewReport.advisory_converged_after_max_rounds
                    ? `第 ${autoReviewReport.llm_review_round ?? 1} 轮后转人工裁定`
                    : autoReviewReport.approved
                      ? `独立复核通过（第 ${autoReviewReport.llm_review_round ?? 1} 轮）`
                      : '待人工复核'}
                </span>
              )}
            </div>

            {autoReviewReport?.reason && (
              <p className="meta-text prose-measure wrap-anywhere">
                复核结论：{autoReviewReport.reason}
              </p>
            )}

            {autoReviewReport && autoReviewReport.issues.length > 0 && (
              <div className="stack-sm">
                <span className="field-label">
                  独立复核保留意见 ({autoReviewReport.issues.length})
                </span>
                {autoReviewReport.issues.map((iss, idx) => (
                  <div key={idx} className="banner banner-warning">
                    <span className="wrap-anywhere">{iss}</span>
                  </div>
                ))}
              </div>
            )}

            {openQuestions.length > 0 && (
              <div className="stack-sm" data-testid="draft-open-questions">
                <span className="field-label">
                  未决问题与待人工复核项 ({openQuestions.length})
                </span>
                {openQuestions.map((oq, idx) => (
                  <div key={idx} className="meta-text wrap-anywhere">
                    • {oq}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Stage 3: 红绿 Diff (图 + 逐项勾选字段表) */}
      <section
        className="flow-stage"
        data-testid="patch-diff-viewer"
        aria-label="红绿差异预览"
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <strong>红绿 Diff（{detail.patch.entries.length} 项变更）</strong>
          <div className="row-wrap">
            <span className="tag tag-success">新增 {addedEntries.length}</span>
            <span className="tag tag-warning">
              修改 {detail.patch.entries.filter((e) => e.op === 'modify').length}
            </span>
            <span className="tag tag-error">
              废弃/删除{' '}
              {
                detail.patch.entries.filter(
                  (e) => e.op === 'deprecate' || e.op === 'delete',
                ).length
              }
            </span>
            {onPreviewDiffInAtlas && detail.patch.entries.length > 0 && (
              <button
                type="button"
                data-testid="btn-preview-diff-atlas"
                disabled={activeDomainId !== domainId}
                title={
                  activeDomainId !== domainId
                    ? '跨领域或新冷启动草稿请先在下方增量补丁子图核对，批准发版上架后可在顶栏切换领域查看全域画布'
                    : undefined
                }
                onClick={() =>
                  onPreviewDiffInAtlas(
                    `${detail.draft.title} (${detail.draft.draft_label})`,
                    detail.merged_bundle,
                    detail.patch.entries.filter((e) => !excludedCodes.has(e.code)),
                  )
                }
              >
                在图谱画布预览 Diff
              </button>
            )}
          </div>
        </div>

        {addedEntries.length > 0 && !isReleasedOrRejected && (
          <div
            className="subtle-region row-wrap"
            style={{ justifyContent: 'space-between' }}
            data-testid="term-selection-summary"
          >
            <div className="row-wrap">
              <strong>
                新增词项勾选：已选 {selectedAddedCount} / 共 {addedEntries.length} 项
              </strong>
              {excludedCodes.size > 0 && (
                <span className="tag tag-warning">
                  已排除 {excludedCodes.size} 项（发版时将重跑 G01–G10 门禁校验）
                </span>
              )}
            </div>
            <div className="row-wrap">
              {excludedCodes.size > 0 && (
                <button
                  type="button"
                  data-testid="btn-select-all-added-terms"
                  onClick={onSelectAllAddedTerms}
                >
                  恢复全选 ({addedEntries.length})
                </button>
              )}
            </div>
          </div>
        )}

        {detail.draft.status === 'approved_released' &&
          (detail.draft.excluded_codes?.length ?? 0) > 0 && (
            <div className="banner banner-subtle" data-testid="released-excluded-summary">
              <span className="wrap-anywhere">
                发版时已取消勾选并剔除 {detail.draft.excluded_codes!.length} 项：
                <span className="code-id"> {detail.draft.excluded_codes!.join(', ')}</span>
              </span>
            </div>
          )}

        {detail.patch.entries.length > 0 && (
          <AtlasCompactGraphStage
            testId="patch-diff-graph"
            mergedBundle={detail.merged_bundle}
            patchEntries={detail.patch.entries}
            excludedCodes={excludedCodes}
            height={260}
          />
        )}

        {detail.draft.import_mode === 'full_snapshot' &&
          ((detail.patch.unmatched_baseline_codes?.length ?? 0) > 0 ||
            detail.patch.pending_deprecations.length > 0) && (
            <div
              className="subtle-region stack-sm"
              data-testid="full-snapshot-reconcile-panel"
            >
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <strong>
                  整包快照对账：待核准基线编码 (
                  {
                    (
                      detail.patch.unmatched_baseline_codes ??
                      detail.patch.pending_deprecations
                    ).length
                  }{' '}
                  项，未核准 {detail.patch.pending_deprecations.length} 项)
                </strong>
                {!isReleasedOrRejected && (
                  <div className="row-wrap">
                    <button
                      type="button"
                      disabled={actionBusy !== null}
                      onClick={() => {
                        const codes =
                          detail.patch.unmatched_baseline_codes ??
                          detail.patch.pending_deprecations;
                        onDeprecationDecisions(
                          Object.fromEntries(codes.map((c) => [c, 'deprecate' as const])),
                        );
                      }}
                    >
                      全部核准软废弃
                    </button>
                    <button
                      type="button"
                      disabled={actionBusy !== null}
                      onClick={() => {
                        const codes =
                          detail.patch.unmatched_baseline_codes ??
                          detail.patch.pending_deprecations;
                        onDeprecationDecisions(
                          Object.fromEntries(codes.map((c) => [c, 'retain' as const])),
                        );
                      }}
                    >
                      全部保留基线
                    </button>
                  </div>
                )}
              </div>
              <div className="stack-sm">
                {(
                  detail.patch.unmatched_baseline_codes ??
                  detail.patch.pending_deprecations
                ).map((code) => {
                  const decision = detail.draft.deprecation_decisions?.[code];
                  return (
                    <div
                      key={code}
                      className="row-wrap"
                      style={{ justifyContent: 'space-between' }}
                    >
                      <div className="row-wrap">
                        <span className="code-id">{code}</span>
                        <span
                          className={`tag ${
                            decision === 'retain'
                              ? 'tag-success'
                              : decision === 'deprecate'
                                ? 'tag-error'
                                : 'tag-warning'
                          }`}
                        >
                          {decision === 'retain'
                            ? '已保留'
                            : decision === 'deprecate'
                              ? '已核准软废弃'
                              : '待核准'}
                        </span>
                      </div>
                      {!isReleasedOrRejected && (
                        <div className="row-wrap">
                          <button
                            type="button"
                            className="btn-danger"
                            data-testid={`btn-approve-deprecate-${code}`}
                            disabled={actionBusy !== null}
                            onClick={() => onDeprecationDecisions({ [code]: 'deprecate' })}
                          >
                            核准软废弃
                          </button>
                          <button
                            type="button"
                            data-testid={`btn-retain-term-${code}`}
                            disabled={actionBusy !== null}
                            onClick={() => onDeprecationDecisions({ [code]: 'retain' })}
                          >
                            保留基线
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

        {visiblePatchEntries.length === 0 ? (
          <p className="meta-text" data-testid="release-diff-empty-for-module">
            {moduleFilter === 'all'
              ? '当前补丁与基线相比无条目字段差异（仅含来源文献或引用）。'
              : `当前筛选分区（${moduleFilter}）在本草稿中无变更条目，可切换其他分区或查看全部模块分区。`}
          </p>
        ) : (
          <div className="diff-table-wrap">
            <table className="diff-table">
              <thead>
                <tr>
                  <th className="term-check-cell">勾选</th>
                  <th>操作</th>
                  <th>类型</th>
                  <th>编码</th>
                  <th>变更字段</th>
                  <th>变更内容与原文溯源</th>
                </tr>
              </thead>
              <tbody>
                {visiblePatchEntries.map((entry, idx) => {
                  const isExcluded =
                    entry.op === 'add' && excludedCodes.has(entry.code);
                  const empAnchor = extractFirstEmpiricalAnchor(entry.after);
                  return (
                    <tr
                      key={`${entry.code}-${idx}`}
                      className={`diff-row-${entry.op} ${
                        isExcluded ? 'diff-row-excluded' : ''
                      }`}
                    >
                      <td className="term-check-cell">
                        {entry.op === 'add' ? (
                          <label className="term-check-label">
                            <input
                              type="checkbox"
                              className="term-check-input"
                              data-testid={`chk-release-term-${entry.code}`}
                              aria-label={`勾选新增词项 ${entry.code}`}
                              disabled={isReleasedOrRejected}
                              checked={!isExcluded}
                              onChange={(e) =>
                                onToggleTermChecked(entry.code, e.target.checked)
                              }
                            />
                          </label>
                        ) : (
                          <span className="meta-text">—</span>
                        )}
                      </td>
                      <td>
                        <span
                          className={`tag ${
                            isExcluded
                              ? ''
                              : entry.op === 'add'
                                ? 'tag-success'
                                : entry.op === 'modify'
                                  ? 'tag-warning'
                                  : 'tag-error'
                          }`}
                        >
                          {isExcluded ? '已排除' : OP_LABELS[entry.op]}
                        </span>
                      </td>
                      <td>{entry.kind}</td>
                      <td className="code-id">{entry.code}</td>
                      <td className="wrap-anywhere">
                        {entry.changed_fields.join(', ') || '全部'}
                      </td>
                      <td className="wrap-anywhere">
                        <div className="stack-sm">
                          {entry.op === 'add' ? (
                            <span>+ {summarizeTermObject(entry.after)}</span>
                          ) : entry.op === 'delete' || entry.op === 'deprecate' ? (
                            <span>
                              - {summarizeTermObject(entry.before)}
                              {entry.after?.replaced_by
                                ? ` → 替换为 ${String(entry.after.replaced_by)}`
                                : ''}
                            </span>
                          ) : (
                            <div className="stack-sm">
                              <span className="meta-text">
                                旧：{summarizeTermObject(entry.before)}
                              </span>
                              <span>新：{summarizeTermObject(entry.after)}</span>
                            </div>
                          )}

                          {empAnchor && (
                            <div className="row-wrap">
                              <span className="meta-text">
                                引文：{empAnchor.source_id}
                                {empAnchor.location ? ` @ ${empAnchor.location}` : ''}
                              </span>
                              <button
                                type="button"
                                data-testid={`btn-draft-term-paper-${entry.code}`}
                                onClick={() =>
                                  onOpenLiterature({
                                    domainId: activeDomainId,
                                    sourceId: empAnchor.source_id,
                                    location: empAnchor.location,
                                    quote: empAnchor.quote,
                                    quoteKind: empAnchor.quote_kind,
                                    fallbackDoi: empAnchor.doi ?? null,
                                  })
                                }
                              >
                                查原文段落
                              </button>
                            </div>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
};
