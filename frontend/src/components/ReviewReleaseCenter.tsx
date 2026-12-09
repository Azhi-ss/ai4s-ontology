import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { apiClient, getExportDraftHtmlUrl } from '../api/client';
import { getAtlasChartPalette } from '../styles/themeTokens';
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

const SOURCE_MODE_LABELS: Record<string, string> = {
  existing_asset: '现成资产展示',
  imported_bundle: '导入包草稿',
  manual_patch: '手工补丁',
};

const OP_LABELS: Record<PatchEntry['op'], string> = {
  add: '新增',
  modify: '修改',
  deprecate: '软废弃',
  delete: '删除',
};

const SAMPLE_SUBGRAPH_JSON = JSON.stringify(
  {
    upserts: {
      entity_types: [],
      relation_types: [],
      properties: [],
      parameter_catalog: [],
    },
    deprecate: [],
    explicit_deletes: [],
    sources: [],
  },
  null,
  2,
);

interface ReviewReleaseCenterProps {
  domainId: string;
  domainName: string;
  headVersion: string;
  selectedVersion: string;
  drafts: DraftSummary[];
  proposals: ChangeProposal[];
  releasesData: ReleasesResponse | null;
  selectedDraftId: string | null;
  onSelectDraftId: (draftId: string) => void;
  onLocateNode: (code: string) => void;
  onOpenQaPaths: () => void;
  onPreviewDiffInAtlas?: (title: string, bundle: OntologyBundle, entries: PatchEntry[]) => void;
  onDraftImported: (detail: DraftDetailResponse) => Promise<void> | void;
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
  selectedVersion,
  drafts,
  proposals,
  releasesData,
  selectedDraftId,
  onSelectDraftId,
  onLocateNode,
  onOpenQaPaths,
  onPreviewDiffInAtlas,
  onDraftImported,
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

  // Import Draft Modal state
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importKind, setImportKind] = useState<'json' | 'archive'>('json');
  const [importTitle, setImportTitle] = useState('');
  const [importDesc, setImportDesc] = useState('');
  const [importLabel, setImportLabel] = useState('V0.2');
  const [importMode, setImportMode] = useState<'subgraph_upsert' | 'full_snapshot'>(
    'subgraph_upsert',
  );
  const [jsonText, setJsonText] = useState(SAMPLE_SUBGRAPH_JSON);
  const [archiveFile, setArchiveFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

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

  const handleImportJson = async (e: React.FormEvent) => {
    e.preventDefault();
    setImportError(null);
    setImporting(true);
    try {
      const parsed = JSON.parse(jsonText) as Record<string, unknown>;
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('导入的 JSON 必须是对象结构。');
      }
      const rawUpserts =
        parsed.upserts && typeof parsed.upserts === 'object'
          ? (parsed.upserts as Record<string, Array<Record<string, unknown>>>)
          : {
              entity_types: Array.isArray(parsed.entity_types)
                ? (parsed.entity_types as Array<Record<string, unknown>>)
                : [],
              relation_types: Array.isArray(parsed.relation_types)
                ? (parsed.relation_types as Array<Record<string, unknown>>)
                : [],
              properties: Array.isArray(parsed.properties)
                ? (parsed.properties as Array<Record<string, unknown>>)
                : [],
              parameter_catalog: Array.isArray(parsed.parameter_catalog)
                ? (parsed.parameter_catalog as Array<Record<string, unknown>>)
                : [],
            };

      const resolvedTitle =
        importTitle.trim() ||
        (typeof parsed.title === 'string' && parsed.title.trim()) ||
        `${domainName} 议题草稿 (${importMode})`;
      const resolvedDesc =
        importDesc.trim() ||
        (typeof parsed.topic_description === 'string' ? parsed.topic_description : '');
      const resolvedBaseline =
        (typeof parsed.baseline_version === 'string' && parsed.baseline_version.trim()) ||
        headVersion ||
        selectedVersion;
      const resolvedLabel =
        importLabel.trim() ||
        (typeof parsed.draft_label === 'string' && parsed.draft_label.trim()) ||
        'V0.2';

      const importedDetail = await apiClient.importDraftJson(domainId, {
        draft_id:
          typeof parsed.draft_id === 'string' && parsed.draft_id.trim()
            ? parsed.draft_id.trim()
            : undefined,
        title: resolvedTitle,
        topic_description: resolvedDesc,
        baseline_version: resolvedBaseline,
        draft_label: resolvedLabel,
        import_mode: importMode,
        upserts: rawUpserts,
        deprecate: Array.isArray(parsed.deprecate)
          ? (parsed.deprecate as Array<Record<string, string | null>>)
          : [],
        explicit_deletes: Array.isArray(parsed.explicit_deletes)
          ? (parsed.explicit_deletes as string[])
          : [],
        sources: Array.isArray(parsed.sources)
          ? (parsed.sources as Array<Record<string, unknown>>)
          : [],
        domain_rules: typeof parsed.domain_rules === 'string' ? parsed.domain_rules : null,
      });

      setImportModalOpen(false);
      await onDraftImported(importedDetail);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入 JSON 草稿失败');
    } finally {
      setImporting(false);
    }
  };

  const handleImportArchive = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!archiveFile) {
      setImportError('请先选择导出包 ZIP 或 JSON 文件。');
      return;
    }
    setImportError(null);
    setImporting(true);
    try {
      const formData = new FormData();
      formData.append('file', archiveFile);
      formData.append('title', importTitle.trim() || archiveFile.name);
      formData.append('import_mode', importMode);
      formData.append('baseline_version', headVersion || selectedVersion);

      const importedDetail = await apiClient.importDraftArchive(domainId, formData);
      setArchiveFile(null);
      setImportModalOpen(false);
      await onDraftImported(importedDetail);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入归档包失败');
    } finally {
      setImporting(false);
    }
  };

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
    if (!reviewComment.trim()) {
      setActionError('驳回或批准发版前必须填写审阅意见。');
      return;
    }
    setActionBusy('reject');
    setActionError(null);
    try {
      await apiClient.rejectDraft(domainId, effectiveDraftId, reviewComment.trim());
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
    if (!reviewComment.trim()) {
      setActionError('批准并发版前必须填写审阅意见。');
      return;
    }
    if (!releaseVersion.trim()) {
      setActionError('请填写或选择新正式版本号。');
      return;
    }
    setActionBusy('release');
    setActionError(null);
    setReleaseSuccess(null);
    try {
      const combinedNotes = releaseNotes.trim()
        ? `${reviewComment.trim()}；${releaseNotes.trim()}`
        : reviewComment.trim();
      const res = await apiClient.releaseDraft(domainId, effectiveDraftId, {
        new_version: releaseVersion.trim(),
        release_notes: combinedNotes,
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

    const pal = getAtlasChartPalette();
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
      const afterObj = (entry.after || entry.before || {}) as Record<string, unknown>;
      ensureNode(
        entry.code,
        typeof afterObj.name === 'string' ? afterObj.name : entry.code,
        entry.op,
      );
      const parentCode =
        typeof afterObj.parent === 'string' ? afterObj.parent : termParent.get(entry.code);
      if (parentCode) {
        ensureNode(parentCode);
        const lkey = `${entry.code}->${parentCode}:inherit`;
        if (!seenLinks.has(lkey) && nodeMap.has(parentCode)) {
          seenLinks.add(lkey);
          linkList.push({
            source: entry.code,
            target: parentCode,
            label: '继承',
            color:
              entry.op === 'add'
                ? pal.diffAdd
                : entry.op === 'modify'
                  ? pal.diffModify
                  : pal.diffDelete,
          });
        }
      }
    }

    const nodes = Array.from(nodeMap.values()).map((n) => {
      const fill =
        n.op === 'add'
          ? pal.diffAddBg
          : n.op === 'modify'
            ? pal.diffModifyBg
            : n.op === 'deprecate' || n.op === 'delete'
              ? pal.diffDeleteBg
              : pal.bgCanvas;
      const borderColor =
        n.op === 'add'
          ? pal.diffAdd
          : n.op === 'modify'
            ? pal.diffModify
            : n.op === 'deprecate' || n.op === 'delete'
              ? pal.diffDelete
              : pal.graphEntity;
      const prefix =
        n.op === 'add' ? '[+] ' : n.op === 'modify' ? '[~] ' : n.op ? '[-] ' : '';
      return {
        id: n.code,
        name: `${prefix}${n.name}`,
        symbolSize: n.op ? 32 : 22,
        itemStyle: {
          color: fill,
          borderColor,
          borderWidth: n.op ? 2.5 : 1.5,
          borderType:
            n.op === 'deprecate' || n.op === 'delete' ? ('dashed' as const) : ('solid' as const),
        },
        label: {
          show: true,
          position: 'right' as const,
          color: pal.textPrimary,
          fontSize: 11,
          fontWeight: n.op ? 600 : 400,
        },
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
              label: { show: false, formatter: l.label, fontSize: 10, color: pal.textSecondary },
              emphasis: { label: { show: true } },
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
  const hasComment = reviewComment.trim().length > 0;
  const canRelease =
    Boolean(detail) &&
    detail!.gate_report.passed &&
    !detail!.is_stale_baseline &&
    !isReleasedOrRejected &&
    releaseVersion.trim().length > 0 &&
    hasComment;

  // Enforce UI-SPEC §4 single solid primary button per view
  const activeStepPrimary: 'modal' | 'rebase' | 'release' | 'import' = importModalOpen
    ? 'modal'
    : detail && !isReleasedOrRejected && detail.is_stale_baseline
      ? 'rebase'
      : detail && !isReleasedOrRejected && detail.gate_report.passed
        ? 'release'
        : 'import';

  const textSamples = detail?.draft?.text_samples ?? [];

  return (
    <section className="page-surface" aria-label="变更与发版">
      <div className="surface-toolbar">
        <div>
          <h2 style={{ fontSize: '16px', fontWeight: 700 }}>
            {domainName} · 变更与发版
          </h2>
          <p className="meta-text">
            单负责人终审流：队列选定 → 来源说明 → 结构门禁 → 红绿 Diff → 必填审阅裁决 → 确认版本号发版。
          </p>
        </div>
        <span className="tag">当前 HEAD：{headVersion}</span>
      </div>

      {/* Continuous 2-Column Layout: Pending Queue | 5-Stage Release Flow */}
      <div className="releases-layout">
        {/* Left Queue */}
        <aside className="releases-queue-pane" aria-label="待处理队列">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <strong>待处理队列 ({drafts.length + proposals.length})</strong>
            <button
              type="button"
              className={activeStepPrimary === 'import' ? 'btn-primary' : ''}
              data-testid="btn-open-import-modal"
              onClick={() => {
                setImportError(null);
                setImportModalOpen(true);
              }}
            >
              导入草稿
            </button>
          </div>

          <div className="queue-list">
            <span className="field-label">议题与草稿 ({drafts.length})</span>
            {drafts.length === 0 ? (
              <p className="meta-text">当前领域暂无草稿，点击上方「导入草稿」新增。</p>
            ) : (
              drafts.map((d) => {
                const isSelected = d.draft_id === effectiveDraftId;
                const statusTone =
                  d.status === 'approved_released'
                    ? 'tag-success'
                    : d.status === 'rejected'
                      ? 'tag-error'
                      : d.status === 'needs_rebase'
                        ? 'tag-warning'
                        : '';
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
                    <div className="row-wrap meta-text">
                      <span>{SOURCE_MODE_LABELS[d.generation_mode] ?? d.generation_mode}</span>
                      <span>·</span>
                      <span>基线 {d.baseline_version}</span>
                      <span>·</span>
                      <span>{d.draft_label}</span>
                    </div>
                  </button>
                );
              })
            )}
          </div>

          <div className="queue-list" data-testid="proposal-list">
            <span className="field-label">变更提案 ({proposals.length})</span>
            {proposals.length === 0 ? (
              <p className="meta-text">暂无变更提案，可从图谱节点或事实缺口抽屉发起。</p>
            ) : (
              proposals.map((prop) => (
                <div
                  key={prop.proposal_id}
                  className="proposal-queue-item"
                  data-testid={`proposal-list-item-${prop.proposal_id}`}
                >
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <strong className="wrap-anywhere">{prop.title}</strong>
                    <span className="tag">{prop.status}</span>
                  </div>
                  <div className="row-wrap meta-text">
                    <span>{prop.gap_id ? `缺口 ${prop.gap_id}` : '节点提改'}</span>
                    <span>·</span>
                    <span>基线 {prop.baseline_version || headVersion}</span>
                  </div>
                  <p className="meta-text wrap-anywhere">{prop.rationale}</p>
                  {prop.target_code && (
                    <div>
                      <button
                        type="button"
                        onClick={() => onLocateNode(prop.target_code!)}
                      >
                        定位 {prop.target_code}
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </aside>

        {/* Right 5-Stage Sequential Workflow */}
        <div className="releases-flow-pane">
          {loadingDetail && !detail ? (
            <p className="meta-text">正在加载草稿详情…</p>
          ) : detailError ? (
            <div className="banner banner-error">
              <span>{detailError}</span>
            </div>
          ) : detail ? (
            <>
              {/* Stage 1: 草稿来源与说明 */}
              <section className="flow-stage" aria-label="草稿来源与说明">
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <div>
                    <h3 style={{ fontSize: '16px', fontWeight: 700 }}>{detail.draft.title}</h3>
                    <p className="meta-text wrap-anywhere">
                      来源：{SOURCE_MODE_LABELS[detail.draft.generation_mode] ?? detail.draft.generation_mode} ·
                      标签 {detail.draft.draft_label} · 基线 {detail.draft.baseline_version} · 模式{' '}
                      {detail.draft.import_mode}
                    </p>
                    <p className="meta-text code-id">{detail.draft.draft_id}</p>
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
                      <p className="prose-measure">{detail.draft.topic_description}</p>
                    )}
                    {textSamples.length > 0 && (
                      <div className="stack-sm">
                        <span className="field-label">
                          正文到图谱溯源样例 ({textSamples.length})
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

                {detail.draft.review_comment && (
                  <div className="subtle-region">
                    <span className="field-label">最近审阅记录</span>
                    <p className="meta-text" style={{ color: 'var(--text-primary)' }}>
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
                  <strong>
                    {detail.is_stale_baseline
                      ? `基线落后：基于 ${detail.draft.baseline_version}，当前最新 HEAD 为 ${headVersion}`
                      : `基线已对齐最新 HEAD (${headVersion})`}
                  </strong>
                  <button
                    type="button"
                    className={activeStepPrimary === 'rebase' ? 'btn-primary' : ''}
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
                      <div key={idx} className="meta-text code-id wrap-anywhere">
                        [{c.code}] {c.field}：{c.reason || '基线与头版本同时修改'}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Stage 2: 结构门禁结果 */}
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
              </section>

              {/* Stage 3: 红绿 Diff (图 + 字段表) */}
              <section
                className="flow-stage"
                data-testid="patch-diff-viewer"
                aria-label="红绿差异预览"
              >
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <strong>红绿 Diff（{detail.patch.entries.length} 项变更）</strong>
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
                        在图谱画布预览 Diff
                      </button>
                    )}
                  </div>
                </div>

                {detail.patch.entries.length > 0 && (
                  <div
                    ref={diffChartRef}
                    data-testid="patch-diff-graph"
                    className="diff-graph-box"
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

                {detail.patch.entries.length === 0 ? (
                  <p className="meta-text">
                    当前补丁与基线相比无条目字段差异（仅含来源文献或示例）。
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
                          <th>变更内容</th>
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
                            <td>{entry.kind}</td>
                            <td className="code-id">{entry.code}</td>
                            <td className="wrap-anywhere">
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
              </section>

              {/* Stage 4 & 5: 批准／驳回（意见必填）+ 发版（确认版本号） */}
              <section className="flow-stage" aria-label="批准驳回与发版">
                <strong>审阅裁决与发版确认</strong>

                {actionError && (
                  <div className="banner banner-error">
                    <span className="wrap-anywhere">{actionError}</span>
                  </div>
                )}

                {releaseSuccess && (
                  <div className="banner banner-success">
                    <span className="wrap-anywhere">
                      发版成功：{releaseSuccess.version} · Git Tag{' '}
                      {releaseSuccess.git_tag ?? `${domainId}/${releaseSuccess.version}`}
                    </span>
                  </div>
                )}

                <div className="two-col-split">
                  <div className="subtle-region form-grid">
                    <div className="field-group">
                      <label className="field-label" htmlFor="review-comment-input">
                        审阅意见 *（批准与驳回均必填）
                      </label>
                      <input
                        id="review-comment-input"
                        data-testid="review-comment-input"
                        type="text"
                        required
                        value={reviewComment}
                        onChange={(e) => setReviewComment(e.target.value)}
                        placeholder="填写审阅结论、批准理由或驳回整改要求"
                        disabled={isReleasedOrRejected}
                      />
                    </div>
                    <div>
                      <button
                        type="button"
                        className="btn-danger"
                        data-testid="btn-reject-draft"
                        disabled={actionBusy !== null || isReleasedOrRejected || !hasComment}
                        onClick={handleReject}
                      >
                        {actionBusy === 'reject' ? '正在驳回…' : '驳回草稿'}
                      </button>
                    </div>
                  </div>

                  <div className="subtle-region form-grid">
                    <div className="field-group">
                      <label className="field-label" htmlFor="release-version-input">
                        确认新正式版本号 *
                      </label>
                      <input
                        id="release-version-input"
                        data-testid="release-version-input"
                        type="text"
                        value={releaseVersion}
                        onChange={(e) => setReleaseVersion(e.target.value)}
                        placeholder="如 1.0.0+import.14"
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
                        发版附注（可选）
                      </label>
                      <input
                        id="release-notes-input"
                        type="text"
                        value={releaseNotes}
                        onChange={(e) => setReleaseNotes(e.target.value)}
                        placeholder="补充变更说明"
                        disabled={isReleasedOrRejected}
                      />
                    </div>

                    <div className="row-wrap">
                      <button
                        type="button"
                        className={activeStepPrimary === 'release' ? 'btn-primary' : ''}
                        data-testid="btn-approve-release"
                        disabled={actionBusy !== null || !canRelease}
                        onClick={handleApproveRelease}
                      >
                        {actionBusy === 'release' ? '正在发版…' : '批准并发版'}
                      </button>
                      {!isReleasedOrRejected && !hasComment && (
                        <span className="meta-text">请先在左侧填写审阅意见</span>
                      )}
                    </div>
                  </div>
                </div>
              </section>
            </>
          ) : (
            <p className="meta-text">请在左侧队列选择草稿，或点击「导入草稿」。</p>
          )}

          {/* Bottom: Git Release Timeline */}
          <section
            className="flow-stage"
            data-testid="git-release-timeline"
            aria-label="版本时间线与 Git Tag"
          >
            <strong>版本时间线（Git Tag）</strong>
            {releasesData ? (
              <div className="stack-sm">
                {releasesData.git_tags && releasesData.git_tags.length > 0 && (
                  <div className="row-wrap">
                    <span className="meta-text">Tags：</span>
                    {releasesData.git_tags.map((tagItem, idx) => {
                      const label =
                        typeof tagItem === 'string'
                          ? tagItem
                          : String(tagItem.tag ?? tagItem.name ?? JSON.stringify(tagItem));
                      return (
                        <span key={idx} className="tag tag-success">
                          {label}
                        </span>
                      );
                    })}
                  </div>
                )}

                {releasesData.releases && releasesData.releases.length > 0 && (
                  <div className="stack-sm">
                    {releasesData.releases.map((rel, idx) => (
                      <div key={idx} className="row-wrap" style={{ justifyContent: 'space-between' }}>
                        <strong>v{String(rel.version ?? '')}</strong>
                        <span className="meta-text">
                          {rel.released_by ? `${String(rel.released_by)}` : ''}
                          {rel.release_notes ? ` · ${String(rel.release_notes)}` : ''}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                {releasesData.review_events && releasesData.review_events.length > 0 && (
                  <div className="stack-sm">
                    <span className="field-label">审阅留痕</span>
                    {releasesData.review_events.map((ev, idx) => (
                      <div key={idx} className="meta-text wrap-anywhere">
                        [{String(ev.created_at ?? ev.timestamp ?? '')}]{' '}
                        {String(ev.action ?? ev.event_type ?? '')} ·{' '}
                        {ev.entity_type ? `${String(ev.entity_type)}:` : ''}
                        {ev.entity_id ? String(ev.entity_id) : String(ev.draft_id ?? '')}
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
          </section>
        </div>
      </div>

      {/* Modal: Import Draft (JSON or Archive Upload) */}
      {importModalOpen && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={() => setImportModalOpen(false)}
        >
          <div
            className="modal-card"
            data-testid="draft-import-modal"
            role="dialog"
            aria-modal="true"
            aria-label="导入本体草稿"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <h3 style={{ fontSize: '16px', fontWeight: 700 }}>
                导入本体草稿（基线 {headVersion}）
              </h3>
              <button type="button" onClick={() => setImportModalOpen(false)}>
                关闭
              </button>
            </div>

            <div className="row-wrap">
              <button
                type="button"
                className={importKind === 'json' ? 'is-selected' : ''}
                onClick={() => setImportKind('json')}
              >
                粘贴 JSON 草稿
              </button>
              <button
                type="button"
                className={importKind === 'archive' ? 'is-selected' : ''}
                onClick={() => setImportKind('archive')}
              >
                上传导出包 (ZIP / JSON)
              </button>
            </div>

            <div className="field-group">
              <span className="field-label">导入合并语义</span>
              <div className="row-wrap">
                <button
                  type="button"
                  data-testid="import-mode-subgraph_upsert"
                  className={importMode === 'subgraph_upsert' ? 'is-selected' : ''}
                  aria-pressed={importMode === 'subgraph_upsert'}
                  onClick={() => setImportMode('subgraph_upsert')}
                >
                  局部增量 (subgraph_upsert)
                </button>
                <button
                  type="button"
                  data-testid="import-mode-full_snapshot"
                  className={importMode === 'full_snapshot' ? 'is-selected' : ''}
                  aria-pressed={importMode === 'full_snapshot'}
                  onClick={() => setImportMode('full_snapshot')}
                >
                  整包快照对账 (full_snapshot)
                </button>
              </div>
            </div>

            {importKind === 'json' ? (
              <form className="form-grid" onSubmit={handleImportJson}>
                <div className="row-wrap">
                  <div className="field-group" style={{ flex: '2 1 200px' }}>
                    <label className="field-label" htmlFor="modal-draft-title">
                      草稿标题（可选）
                    </label>
                    <input
                      id="modal-draft-title"
                      type="text"
                      value={importTitle}
                      onChange={(e) => setImportTitle(e.target.value)}
                      placeholder="如：补充造粒工艺与粒度指标"
                    />
                  </div>
                  <div className="field-group" style={{ flex: '1 1 100px' }}>
                    <label className="field-label" htmlFor="modal-draft-label">
                      草稿标签
                    </label>
                    <input
                      id="modal-draft-label"
                      type="text"
                      value={importLabel}
                      onChange={(e) => setImportLabel(e.target.value)}
                      placeholder="V0.2"
                    />
                  </div>
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="modal-draft-desc">
                    变更说明（可选）
                  </label>
                  <input
                    id="modal-draft-desc"
                    type="text"
                    value={importDesc}
                    onChange={(e) => setImportDesc(e.target.value)}
                    placeholder="简述本次新增或修订范围"
                  />
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="draft-json-input">
                    草稿 JSON 内容
                  </label>
                  <textarea
                    id="draft-json-input"
                    data-testid="draft-json-input"
                    rows={10}
                    value={jsonText}
                    onChange={(e) => setJsonText(e.target.value)}
                  />
                </div>

                {importError && (
                  <div className="banner banner-error">
                    <span className="wrap-anywhere">{importError}</span>
                  </div>
                )}

                <div className="row-wrap">
                  <button
                    type="submit"
                    className="btn-primary"
                    data-testid="btn-import-draft-json"
                    disabled={importing}
                  >
                    {importing ? '正在导入…' : '导入并校验门禁'}
                  </button>
                </div>
              </form>
            ) : (
              <form className="form-grid" onSubmit={handleImportArchive}>
                <div className="field-group">
                  <label className="field-label">草稿名称（可选）</label>
                  <input
                    type="text"
                    value={importTitle}
                    onChange={(e) => setImportTitle(e.target.value)}
                    placeholder="如：外部导出包导入"
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">选择导出包 (.zip / .json)</label>
                  <input
                    type="file"
                    accept=".zip,.json"
                    onChange={(e) => setArchiveFile(e.target.files?.[0] ?? null)}
                  />
                </div>
                {importError && (
                  <div className="banner banner-error">
                    <span className="wrap-anywhere">{importError}</span>
                  </div>
                )}
                <div className="row-wrap">
                  <button type="submit" className="btn-primary" disabled={importing}>
                    {importing ? '正在上传导入…' : '上传并校验门禁'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
