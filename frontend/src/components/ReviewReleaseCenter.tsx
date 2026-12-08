import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { apiClient, getExportDraftHtmlUrl } from '../api/client';
import type {
  ChangeProposal,
  DraftDetailResponse,
  DraftSummary,
  OntologyBundle,
  PatchEntry,
  RebaseConflict,
  ReleaseResponse,
  ReleasesResponse,
} from '../types/ontology';

const STATUS_LABELS: Record<string, string> = {
  draft_for_audit: '待审草稿',
  approved_released: '已批准发版',
  rejected: '已驳回',
  needs_rebase: '基线落后需变基',
};

const OP_LABELS: Record<PatchEntry['op'], string> = {
  add: '新增',
  modify: '修改',
  deprecate: '软废弃',
  delete: '删除',
};

interface ReviewReleaseCenterProps {
  domainId: string;
  domainName: string;
  headVersion: string;
  drafts: DraftSummary[];
  proposals: ChangeProposal[];
  releasesData: ReleasesResponse | null;
  selectedDraftId: string | null;
  onSelectDraftId: (draftId: string) => void;
  onLocateNode: (code: string) => void;
  onPreviewDiffInAtlas?: (title: string, bundle: OntologyBundle, entries: PatchEntry[]) => void;
  onDraftsChanged: () => Promise<void> | void;
  onReleaseSucceeded: (newVersion: string) => Promise<void> | void;
}

function summarizeTermObject(obj: Record<string, unknown> | null | undefined): string {
  if (!obj) return '—';
  const parts: string[] = [];
  if (obj.name) parts.push(`名称: ${String(obj.name)}`);
  if (obj.module) parts.push(`模块: ${String(obj.module)}`);
  if (obj.parent) parts.push(`父类: ${String(obj.parent)}`);
  if (obj.adoption_status) parts.push(`采纳态: ${String(obj.adoption_status)}`);
  if (obj.lifecycle_status) parts.push(`生命周期: ${String(obj.lifecycle_status)}`);
  if (obj.replaced_by) parts.push(`替代编码: ${String(obj.replaced_by)}`);
  if (Array.isArray(obj.evidence)) parts.push(`证据: ${obj.evidence.length} 条`);
  return parts.join(' | ') || JSON.stringify(obj).slice(0, 120);
}

export const ReviewReleaseCenter: React.FC<ReviewReleaseCenterProps> = ({
  domainId,
  domainName,
  headVersion,
  drafts,
  proposals,
  releasesData,
  selectedDraftId,
  onSelectDraftId,
  onLocateNode,
  onPreviewDiffInAtlas,
  onDraftsChanged,
  onReleaseSucceeded,
}) => {
  const effectiveDraftId = useMemo(() => {
    if (selectedDraftId && drafts.some((d) => d.draft_id === selectedDraftId)) {
      return selectedDraftId;
    }
    return drafts[0]?.draft_id ?? null;
  }, [selectedDraftId, drafts]);

  const [detail, setDetail] = useState<DraftDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [reviewComment, setReviewComment] = useState('');
  const [releaseVersion, setReleaseVersion] = useState('');
  const [releaseNotes, setReleaseNotes] = useState('');

  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [rebaseConflicts, setRebaseConflicts] = useState<RebaseConflict[]>([]);
  const [releaseSuccess, setReleaseSuccess] = useState<ReleaseResponse | null>(null);
  const diffChartRef = useRef<HTMLDivElement | null>(null);
  const diffChartInstanceRef = useRef<echarts.ECharts | null>(null);

  const fetchDetail = async (draftId: string) => {
    setLoadingDetail(true);
    setDetailError(null);
    try {
      const res = await apiClient.getDraftDetail(domainId, draftId);
      setDetail(res);
      setReleaseVersion((prev) => {
        if (res.recommended_versions && res.recommended_versions.length > 0) {
          return res.recommended_versions[0];
        }
        return prev;
      });
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : '加载草稿详情失败');
      setDetail(null);
    } finally {
      setLoadingDetail(false);
    }
  };

  useEffect(() => {
    setActionError(null);
    setRebaseConflicts([]);
    setReleaseSuccess(null);
    setReviewComment('');
    setReleaseNotes('');
    if (!effectiveDraftId) {
      setDetail(null);
      return;
    }
    fetchDetail(effectiveDraftId);
  }, [domainId, effectiveDraftId]);

  const handleRebase = async () => {
    if (!effectiveDraftId) return;
    setActionBusy('rebase');
    setActionError(null);
    setRebaseConflicts([]);
    try {
      const res = await apiClient.rebaseDraft(domainId, effectiveDraftId);
      if (!res.success && res.conflicts && res.conflicts.length > 0) {
        setRebaseConflicts(res.conflicts);
        setActionError('自动变基检测到编码字段碰撞，请先解决冲突或调整草稿。');
      } else {
        await onDraftsChanged();
        await fetchDetail(effectiveDraftId);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '自动变基失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleReject = async () => {
    if (!effectiveDraftId) return;
    setActionBusy('reject');
    setActionError(null);
    try {
      await apiClient.rejectDraft(
        domainId,
        effectiveDraftId,
        reviewComment.trim() || '领域负责人驳回修订',
      );
      await onDraftsChanged();
      await fetchDetail(effectiveDraftId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '驳回草稿失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleApproveRelease = async () => {
    if (!effectiveDraftId) return;
    if (!releaseVersion.trim()) {
      setActionError('请填写或选择新发布版本号。');
      return;
    }
    setActionBusy('release');
    setActionError(null);
    setReleaseSuccess(null);
    try {
      const res = await apiClient.releaseDraft(domainId, effectiveDraftId, {
        new_version: releaseVersion.trim(),
        release_notes: releaseNotes.trim() || detail?.draft.title || '',
      });
      setReleaseSuccess(res);
      await onReleaseSucceeded(res.version);
      await fetchDetail(effectiveDraftId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '批准并发版失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleDeprecationDecisions = async (
    decisions: Record<string, 'deprecate' | 'retain'>,
  ) => {
    if (!effectiveDraftId) return;
    setActionBusy('deprecations');
    setActionError(null);
    try {
      const updatedDetail = await apiClient.updateDraftDeprecations(
        domainId,
        effectiveDraftId,
        decisions,
      );
      setDetail(updatedDetail);
      await onDraftsChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新整包废弃核准失败');
    } finally {
      setActionBusy(null);
    }
  };

  useEffect(() => {
    const host = diffChartRef.current;
    if (!host || !detail || detail.patch.entries.length === 0) {
      if (diffChartInstanceRef.current) {
        diffChartInstanceRef.current.dispose();
        diffChartInstanceRef.current = null;
      }
      return;
    }

    if (!diffChartInstanceRef.current) {
      diffChartInstanceRef.current = echarts.init(host);
    }
    const chart = diffChartInstanceRef.current;
    const bundle = detail.merged_bundle;
    const termName = new Map<string, string>();
    const termParent = new Map<string, string | null>();
    for (const e of bundle.entity_types) {
      termName.set(e.code, e.name);
      termParent.set(e.code, e.parent ?? null);
    }
    for (const r of bundle.relation_types) termName.set(r.code, r.name);
    for (const p of bundle.properties) termName.set(p.code, p.name);
    for (const p of bundle.parameter_catalog) termName.set(p.code, p.name);

    const opByCode = new Map<string, PatchEntry['op']>();
    const nodeMap = new Map<string, { code: string; name: string; op?: PatchEntry['op'] }>();
    const linkList: Array<{ source: string; target: string; label: string; color: string }> = [];
    const seenLinks = new Set<string>();

    const ensureNode = (code: string, fallbackName?: string, op?: PatchEntry['op']) => {
      if (!code || nodeMap.size >= 40) return;
      const existing = nodeMap.get(code);
      if (existing) {
        if (op && !existing.op) existing.op = op;
        return;
      }
      nodeMap.set(code, { code, name: termName.get(code) || fallbackName || code, op });
    };

    for (const entry of detail.patch.entries.slice(0, 20)) {
      opByCode.set(entry.code, entry.op);
      const afterObj = (entry.after || entry.before || {}) as Record<string, unknown>;
      ensureNode(entry.code, typeof afterObj.name === 'string' ? afterObj.name : entry.code, entry.op);
      const parentCode = typeof afterObj.parent === 'string' ? afterObj.parent : termParent.get(entry.code);
      if (parentCode) {
        ensureNode(parentCode);
        const lkey = `${entry.code}->${parentCode}:inherit`;
        if (!seenLinks.has(lkey) && nodeMap.has(parentCode)) {
          seenLinks.add(lkey);
          linkList.push({
            source: entry.code,
            target: parentCode,
            label: '继承',
            color: entry.op === 'add' ? '#296b68' : entry.op === 'modify' ? '#b57750' : '#9e3f3a',
          });
        }
      }
    }

    const nodes = Array.from(nodeMap.values()).map((n) => {
      const fill =
        n.op === 'add'
          ? '#d9ece7'
          : n.op === 'modify'
            ? '#f5e6d8'
            : n.op === 'deprecate' || n.op === 'delete'
              ? '#f4e1df'
              : '#e8efed';
      const borderColor =
        n.op === 'add'
          ? '#296b68'
          : n.op === 'modify'
            ? '#b57750'
            : n.op === 'deprecate' || n.op === 'delete'
              ? '#9e3f3a'
              : '#4d8d87';
      const prefix =
        n.op === 'add' ? '[+] ' : n.op === 'modify' ? '[~] ' : n.op ? '[-] ' : '';
      return {
        id: n.code,
        name: `${prefix}${n.name}`,
        symbolSize: n.op ? 34 : 24,
        itemStyle: {
          color: fill,
          borderColor,
          borderWidth: n.op ? 2.5 : 1.5,
          borderType: n.op === 'deprecate' || n.op === 'delete' ? ('dashed' as const) : ('solid' as const),
        },
        label: { show: true, position: 'right' as const, color: '#263b3a', fontSize: 11, fontWeight: n.op ? 700 : 500 },
      };
    });

    chart.setOption(
      {
        animationDuration: 150,
        tooltip: { trigger: 'item' },
        series: [
          {
            type: 'graph',
            layout: 'force',
            roam: true,
            edgeSymbol: ['none', 'arrow'],
            edgeSymbolSize: [4, 7],
            force: { repulsion: 220, edgeLength: [80, 130], gravity: 0.1 },
            data: nodes,
            links: linkList.map((l) => ({
              source: l.source,
              target: l.target,
              lineStyle: { color: l.color, width: 1.8, type: 'dashed' as const },
              label: { show: true, formatter: l.label, fontSize: 10, color: '#74817c' },
            })),
          },
        ],
      },
      true,
    );

    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(host);
    return () => observer.disconnect();
  }, [detail]);

  useEffect(() => {
    return () => {
      if (diffChartInstanceRef.current) {
        diffChartInstanceRef.current.dispose();
        diffChartInstanceRef.current = null;
      }
    };
  }, []);

  const isReleasedOrRejected =
    detail?.draft.status === 'approved_released' ||
    detail?.draft.status === 'rejected';
  const canRelease =
    Boolean(detail) &&
    detail!.gate_report.passed &&
    !detail!.is_stale_baseline &&
    !isReleasedOrRejected &&
    releaseVersion.trim().length > 0;

  return (
    <section className="panel stack-md" aria-label="审阅与版本演进中心">
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <div className="stack-sm">
          <h2 style={{ fontSize: '20px', fontWeight: 800 }}>
            {domainName} · 审阅与版本演进中心
          </h2>
          <p className="meta-text prose-measure">
            单负责人终审入口：核验结构门禁、审阅补丁红绿差异、执行无碰撞自动变基或批驳发版，发版后自动在资产仓生成不可变版本与 Git Tag。
          </p>
        </div>
        <span className="tag mono">当前 HEAD：{headVersion}</span>
      </div>

      <div className="two-col-layout">
        {/* Left column: Draft queue + Change Proposals */}
        <div className="stack-md">
          <div className="inner-box stack-sm">
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <strong>议题草稿队列 ({drafts.length})</strong>
            </div>

            {drafts.length === 0 ? (
              <p className="meta-text">当前领域暂无议题草稿，可前往「议题与草稿导入」新增。</p>
            ) : (
              <div className="review-list">
                {drafts.map((d) => {
                  const isSelected = d.draft_id === effectiveDraftId;
                  const statusTone =
                    d.status === 'approved_released'
                      ? 'tag-success'
                      : d.status === 'rejected'
                        ? 'tag-error'
                        : d.status === 'needs_rebase'
                          ? 'tag-warning'
                          : 'tag-selected';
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
                          {STATUS_LABELS[d.status] ?? d.status}
                        </span>
                      </div>
                      <div className="row-wrap">
                        <span className="tag mono">{d.draft_label}</span>
                        <span className="meta-text mono">基线 {d.baseline_version}</span>
                        <span className="meta-text mono">{d.import_mode}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="inner-box stack-sm" data-testid="proposal-list">
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <strong>变更提案清单 ({proposals.length})</strong>
            </div>
            {proposals.length === 0 ? (
              <p className="meta-text">暂无变更提案，可从图谱节点或事实缺口抽屉发起。</p>
            ) : (
              <div className="stack-sm">
                {proposals.map((prop) => (
                  <div key={prop.proposal_id} className="evidence-card">
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <strong className="wrap-anywhere">{prop.title}</strong>
                      <span className="tag">{prop.status}</span>
                    </div>
                    <div className="row-wrap">
                      {prop.target_code && (
                        <button
                          type="button"
                          onClick={() => onLocateNode(prop.target_code!)}
                        >
                          定位 {prop.target_code}
                        </button>
                      )}
                      {prop.stage && <span className="tag">{prop.stage}</span>}
                      {prop.gap_id && (
                        <span className="meta-text mono">关联缺口 {prop.gap_id}</span>
                      )}
                    </div>
                    <p className="meta-text wrap-anywhere prose-measure">
                      {prop.rationale}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Right column: Selected Draft Gate, Diff, Rebase/Reject/Release, Git Timeline */}
        <div className="stack-md">
          {loadingDetail && !detail ? (
            <div className="inner-box">
              <p>正在加载草稿门禁报告与补丁差异…</p>
            </div>
          ) : detailError ? (
            <div className="banner banner-error">
              <span>{detailError}</span>
            </div>
          ) : detail ? (
            <>
              {/* Draft Summary Header & Stale Baseline Rebase */}
              <div className="inner-box stack-sm">
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <div>
                    <h3 style={{ fontSize: '18px', fontWeight: 800 }}>
                      {detail.draft.title}
                    </h3>
                    <p className="meta-text mono wrap-anywhere">
                      ID: {detail.draft.draft_id} · 标签: {detail.draft.draft_label} · 基线:{' '}
                      {detail.draft.baseline_version} · 模式: {detail.draft.import_mode}
                    </p>
                  </div>
                  <div className="row-wrap">
                    <a
                      className="btn-link"
                      data-testid="btn-export-draft-html"
                      href={getExportDraftHtmlUrl(domainId, detail.draft.draft_id)}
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
                      {STATUS_LABELS[detail.draft.status] ?? detail.draft.status}
                    </span>
                  </div>
                </div>

                {detail.draft.degradation_notice && (
                  <div className="banner banner-warning">
                    <span>{detail.draft.degradation_notice}</span>
                  </div>
                )}

                {detail.draft.review_comment && (
                  <div className="subtle-box">
                    <span className="field-label">历史审阅意见</span>
                    <p className="meta-text" style={{ color: 'var(--design-text-primary)' }}>
                      {detail.draft.review_comment}
                      {detail.draft.reviewed_by ? ` — ${detail.draft.reviewed_by}` : ''}
                    </p>
                  </div>
                )}

                <div
                  className={`banner ${
                    detail.is_stale_baseline ? 'banner-warning' : 'banner-subtle'
                  }`}
                >
                  <div className="stack-sm">
                    <strong>
                      {detail.is_stale_baseline
                        ? `基线落后：草稿基于 ${detail.draft.baseline_version}，当前最新 HEAD 为 ${headVersion}`
                        : `基线已对齐最新 HEAD (${headVersion})`}
                    </strong>
                  </div>
                  <button
                    type="button"
                    data-testid="btn-rebase-draft"
                    disabled={
                      actionBusy !== null ||
                      isReleasedOrRejected ||
                      !detail.is_stale_baseline
                    }
                    onClick={handleRebase}
                  >
                    {actionBusy === 'rebase' ? '正在变基…' : '自动变基到最新版'}
                  </button>
                </div>

                {rebaseConflicts.length > 0 && (
                  <div className="banner banner-error stack-sm">
                    <strong>检测到变基冲突 ({rebaseConflicts.length})</strong>
                    {rebaseConflicts.map((c, idx) => (
                      <div key={idx} className="meta-text mono wrap-anywhere" style={{ color: 'inherit' }}>
                        [{c.code}] 字段 {c.field}：{c.reason || '基线与当前头版本同时修改'}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Structural Gate Report */}
              <div className="inner-box stack-sm" data-testid="structural-gate-report">
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <strong>结构门禁校验报告（Structural Gate）</strong>
                  <span
                    className={`tag ${
                      detail.gate_report.passed ? 'tag-success' : 'tag-error'
                    }`}
                  >
                    {detail.gate_report.passed ? '门禁通过' : '门禁拦截'} · 错误{' '}
                    {detail.gate_report.error_count} / 警告 {detail.gate_report.warning_count}
                  </span>
                </div>

                {detail.gate_report.errors.length > 0 && (
                  <div className="stack-sm">
                    {detail.gate_report.errors.map((err, idx) => (
                      <div key={`err-${idx}`} className="banner banner-error">
                        <div className="stack-sm">
                          <strong className="mono">
                            [{err.rule_id}] {err.code ? `编码 ${err.code}` : ''}
                          </strong>
                          <span>{err.message}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {detail.gate_report.warnings.length > 0 && (
                  <div className="stack-sm">
                    {detail.gate_report.warnings.map((warn, idx) => (
                      <div key={`warn-${idx}`} className="banner banner-warning">
                        <div className="stack-sm">
                          <strong className="mono">
                            [{warn.rule_id}] {warn.code ? `编码 ${warn.code}` : ''}
                          </strong>
                          <span>{warn.message}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {detail.gate_report.errors.length === 0 &&
                  detail.gate_report.warnings.length === 0 && (
                    <p className="meta-text">
                      全部六项确定性规则（编码唯一、引用闭合、继承无环、端点合法、证据非空、软废弃隔离）均无异常。
                    </p>
                  )}
              </div>

              {/* Patch Diff Viewer (Graph Diff + Flat high-density table) */}
              <div className="inner-box stack-sm" data-testid="patch-diff-viewer">
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <strong>补丁结构化差异 ({detail.patch.entries.length} 项变更)</strong>
                  <div className="row-wrap">
                    <span className="tag tag-success">
                      新增 {detail.patch.entries.filter((e) => e.op === 'add').length}
                    </span>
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
                        onClick={() =>
                          onPreviewDiffInAtlas(
                            `${detail.draft.title} (${detail.draft.draft_label})`,
                            detail.merged_bundle,
                            detail.patch.entries,
                          )
                        }
                      >
                        在主画布预览红绿 Diff
                      </button>
                    )}
                  </div>
                </div>

                {detail.patch.entries.length > 0 && (
                  <div
                    ref={diffChartRef}
                    data-testid="patch-diff-graph"
                    style={{
                      width: '100%',
                      height: '240px',
                      border: '1.5px solid var(--design-ink)',
                      borderRadius: '10px',
                      background: 'var(--design-bg-surface)',
                    }}
                  />
                )}

                {detail.draft.import_mode === 'full_snapshot' &&
                  ((detail.patch.unmatched_baseline_codes?.length ?? 0) > 0 ||
                    detail.patch.pending_deprecations.length > 0) && (
                    <div
                      className="subtle-box stack-sm"
                      data-testid="full-snapshot-reconcile-panel"
                    >
                      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                        <strong>
                          整包快照对账：待逐条核准基线编码 (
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
                                handleDeprecationDecisions(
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
                                handleDeprecationDecisions(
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
                              className="evidence-card"
                              style={{
                                display: 'flex',
                                justifyContent: 'space-between',
                                alignItems: 'center',
                                gap: '8px',
                                flexWrap: 'wrap',
                              }}
                            >
                              <div className="row-wrap">
                                <span className="mono">{code}</span>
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
                                    data-testid={`btn-approve-deprecate-${code}`}
                                    disabled={actionBusy !== null}
                                    onClick={() =>
                                      handleDeprecationDecisions({ [code]: 'deprecate' })
                                    }
                                  >
                                    核准软废弃
                                  </button>
                                  <button
                                    type="button"
                                    data-testid={`btn-retain-term-${code}`}
                                    disabled={actionBusy !== null}
                                    onClick={() =>
                                      handleDeprecationDecisions({ [code]: 'retain' })
                                    }
                                  >
                                    保留基线条目
                                  </button>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                {detail.patch.entries.length === 0 ? (
                  <p className="meta-text">
                    当前补丁与基线相比无概念条目增删改差异（可能仅包含样例或来源文献）。
                  </p>
                ) : (
                  <div className="diff-table-wrap">
                    <table className="diff-table">
                      <thead>
                        <tr>
                          <th>操作</th>
                          <th>类型</th>
                          <th>编码</th>
                          <th>变更字段</th>
                          <th>变更摘要 (Before → After)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.patch.entries.map((entry, idx) => (
                          <tr key={`${entry.code}-${idx}`} className={`diff-row-${entry.op}`}>
                            <td>
                              <span
                                className={`tag ${
                                  entry.op === 'add'
                                    ? 'tag-success'
                                    : entry.op === 'modify'
                                      ? 'tag-warning'
                                      : 'tag-error'
                                }`}
                              >
                                {OP_LABELS[entry.op]}
                              </span>
                            </td>
                            <td className="mono">{entry.kind}</td>
                            <td className="mono">{entry.code}</td>
                            <td className="mono wrap-anywhere">
                              {entry.changed_fields.join(', ') || '全部'}
                            </td>
                            <td className="wrap-anywhere">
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
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Single-Owner Review Decision Controls */}
              <div className="inner-box stack-md">
                <h4 style={{ fontSize: '15px', fontWeight: 800 }}>
                  领域负责人裁决（驳回 / 批准并发版）
                </h4>

                {actionError && (
                  <div className="banner banner-error">
                    <span className="wrap-anywhere">{actionError}</span>
                  </div>
                )}

                {releaseSuccess && (
                  <div className="banner banner-success">
                    <div className="stack-sm">
                      <strong>发版成功：版本 {releaseSuccess.version} 已写入资产仓</strong>
                      <span className="meta-text mono" style={{ color: 'inherit' }}>
                        Git Tag: {releaseSuccess.git_tag ?? `${domainId}/${releaseSuccess.version}`}
                        {releaseSuccess.git_commit ? ` · Commit: ${releaseSuccess.git_commit}` : ''}
                      </span>
                    </div>
                  </div>
                )}

                <div className="two-col-layout">
                  <div className="subtle-box form-grid">
                    <div className="field-group">
                      <label className="field-label" htmlFor="review-comment-input">
                        审阅意见 / 驳回理由
                      </label>
                      <input
                        id="review-comment-input"
                        data-testid="review-comment-input"
                        type="text"
                        value={reviewComment}
                        onChange={(e) => setReviewComment(e.target.value)}
                        placeholder="填写驳回或修订说明"
                        disabled={isReleasedOrRejected}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn-danger"
                      data-testid="btn-reject-draft"
                      disabled={actionBusy !== null || isReleasedOrRejected}
                      onClick={handleReject}
                    >
                      {actionBusy === 'reject' ? '正在驳回…' : '驳回草稿'}
                    </button>
                  </div>

                  <div className="subtle-box form-grid">
                    <div className="field-group">
                      <label className="field-label" htmlFor="release-version-input">
                        新正式版本号（支持 SemVer 或 +import.N）
                      </label>
                      <input
                        id="release-version-input"
                        data-testid="release-version-input"
                        type="text"
                        className="mono"
                        value={releaseVersion}
                        onChange={(e) => setReleaseVersion(e.target.value)}
                        placeholder="例如 1.0.0+import.14 或 1.1.0"
                        disabled={isReleasedOrRejected}
                      />
                      {detail.recommended_versions.length > 0 && (
                        <div className="row-wrap">
                          <span className="meta-text">推荐：</span>
                          {detail.recommended_versions.map((ver) => (
                            <button
                              key={ver}
                              type="button"
                              disabled={isReleasedOrRejected}
                              onClick={() => setReleaseVersion(ver)}
                            >
                              {ver}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="field-group">
                      <label className="field-label" htmlFor="release-notes-input">
                        发版说明（可选）
                      </label>
                      <input
                        id="release-notes-input"
                        type="text"
                        value={releaseNotes}
                        onChange={(e) => setReleaseNotes(e.target.value)}
                        placeholder="记录本次发版变更要点"
                        disabled={isReleasedOrRejected}
                      />
                    </div>

                    <button
                      type="button"
                      className="btn-primary"
                      data-testid="btn-approve-release"
                      disabled={actionBusy !== null || !canRelease}
                      onClick={handleApproveRelease}
                    >
                      {actionBusy === 'release' ? '正在发版并打标…' : '批准并发版'}
                    </button>

                    {!detail.gate_report.passed && (
                      <span className="meta-text" style={{ color: 'var(--design-semantic-error)' }}>
                        结构门禁存在阻断错误，发版已禁用。
                      </span>
                    )}
                    {detail.is_stale_baseline && detail.gate_report.passed && (
                      <span className="meta-text" style={{ color: 'var(--design-semantic-warning)' }}>
                        草稿基线落后于 HEAD，请先点击「自动变基到最新版」。
                      </span>
                    )}
                  </div>
                </div>
              </div>
            </>
          ) : (
            <div className="inner-box">
              <p className="meta-text">请选择左侧草稿查看结构门禁、红绿 Diff 与发版操作。</p>
            </div>
          )}

          {/* Git Release Timeline */}
          <div className="inner-box stack-sm" data-testid="git-release-timeline">
            <strong>版本发布与 Git Tag 演进时间线</strong>
            {releasesData ? (
              <div className="stack-sm">
                {releasesData.git_tags && releasesData.git_tags.length > 0 && (
                  <div className="row-wrap">
                    <span className="meta-text">Git Tags：</span>
                    {releasesData.git_tags.map((tagItem, idx) => {
                      const label =
                        typeof tagItem === 'string'
                          ? tagItem
                          : String(tagItem.tag ?? tagItem.name ?? JSON.stringify(tagItem));
                      return (
                        <span key={idx} className="tag tag-success mono">
                          {label}
                        </span>
                      );
                    })}
                  </div>
                )}

                {releasesData.releases && releasesData.releases.length > 0 && (
                  <div className="stack-sm">
                    {releasesData.releases.map((rel, idx) => (
                      <div key={idx} className="evidence-card">
                        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                          <strong className="mono">
                            v{String(rel.version ?? '')}
                          </strong>
                          <span className="meta-text">
                            {rel.released_by ? `发版人：${String(rel.released_by)}` : ''}{' '}
                            {rel.released_at ? `· ${String(rel.released_at)}` : ''}
                          </span>
                        </div>
                        {Boolean(rel.parent_version) && (
                          <span className="meta-text mono">
                            基线：{String(rel.parent_version)}
                          </span>
                        )}
                        {Boolean(rel.release_notes) && (
                          <span className="meta-text">{String(rel.release_notes)}</span>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                {releasesData.review_events && releasesData.review_events.length > 0 && (
                  <div className="stack-sm">
                    <span className="field-label">审阅事件留痕</span>
                    {releasesData.review_events.map((ev, idx) => (
                      <div key={idx} className="meta-text mono wrap-anywhere">
                        [{String(ev.created_at ?? ev.timestamp ?? '')}] {String(ev.action ?? ev.event_type ?? '')} ·{' '}
                        {ev.entity_type ? `${String(ev.entity_type)}:` : ''}
                        {String(ev.entity_id ?? ev.draft_id ?? '')}
                        {ev.actor_name ? ` · ${String(ev.actor_name)}` : ''}
                        {ev.comment ? ` · ${String(ev.comment)}` : ''}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <p className="meta-text">正在加载版本历史…</p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
};
