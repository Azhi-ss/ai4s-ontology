import React, { useEffect, useState } from 'react';
import { apiClient, getExportDraftHtmlUrl } from '../api/client';
import type {
  DraftDetailResponse,
  DraftSummary,
} from '../types/ontology';

interface TopicDraftStudioProps {
  domainId: string;
  domainName: string;
  headVersion: string;
  selectedVersion: string;
  drafts: DraftSummary[];
  onOpenQaPaths: (startCode?: string, targetCode?: string) => void;
  onDraftImported: (detail: DraftDetailResponse) => void;
  onOpenReviewForDraft: (draftId: string) => void;
}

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

export const TopicDraftStudio: React.FC<TopicDraftStudioProps> = ({
  domainId,
  domainName,
  headVersion,
  selectedVersion,
  drafts,
  onOpenQaPaths,
  onDraftImported,
  onOpenReviewForDraft,
}) => {
  const existingAssetDraftSummary = drafts.find(
    (d) => d.generation_mode === 'existing_asset',
  );

  const [existingDetail, setExistingDetail] = useState<DraftDetailResponse | null>(null);
  const [loadingExisting, setLoadingExisting] = useState(false);

  // JSON Import form state
  const [title, setTitle] = useState('');
  const [topicDesc, setTopicDesc] = useState('');
  const [draftLabel, setDraftLabel] = useState('V0.2');
  const [importMode, setImportMode] = useState<'subgraph_upsert' | 'full_snapshot'>(
    'subgraph_upsert',
  );
  const [jsonText, setJsonText] = useState(SAMPLE_SUBGRAPH_JSON);
  const [importingJson, setImportingJson] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [lastImported, setLastImported] = useState<DraftDetailResponse | null>(null);

  // Archive upload state
  const [archiveFile, setArchiveFile] = useState<File | null>(null);
  const [archiveTitle, setArchiveTitle] = useState('');
  const [importingArchive, setImportingArchive] = useState(false);

  useEffect(() => {
    setLastImported(null);
    setImportError(null);
    if (!existingAssetDraftSummary) {
      setExistingDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingExisting(true);
    apiClient
      .getDraftDetail(domainId, existingAssetDraftSummary.draft_id)
      .then((res) => {
        if (!cancelled) setExistingDetail(res);
      })
      .catch(() => {
        if (!cancelled) setExistingDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingExisting(false);
      });

    return () => {
      cancelled = true;
    };
  }, [domainId, existingAssetDraftSummary?.draft_id]);

  const handleImportJson = async (e: React.FormEvent) => {
    e.preventDefault();
    setImportError(null);
    setImportingJson(true);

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
        title.trim() ||
        (typeof parsed.title === 'string' && parsed.title.trim()) ||
        `${domainName} 议题草稿 (${importMode})`;

      const resolvedDesc =
        topicDesc.trim() ||
        (typeof parsed.topic_description === 'string' ? parsed.topic_description : '');

      const resolvedBaseline =
        (typeof parsed.baseline_version === 'string' && parsed.baseline_version.trim()) ||
        headVersion ||
        selectedVersion;

      const resolvedLabel =
        draftLabel.trim() ||
        (typeof parsed.draft_label === 'string' && parsed.draft_label.trim()) ||
        'V0.2';

      const detail = await apiClient.importDraftJson(domainId, {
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
        domain_rules:
          typeof parsed.domain_rules === 'string' ? parsed.domain_rules : null,
      });

      setLastImported(detail);
      onDraftImported(detail);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入 JSON 草稿失败');
    } finally {
      setImportingJson(false);
    }
  };

  const handleImportArchive = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!archiveFile) {
      setImportError('请先选择导出包 ZIP 或 JSON 文件。');
      return;
    }
    setImportError(null);
    setImportingArchive(true);
    try {
      const formData = new FormData();
      formData.append('file', archiveFile);
      formData.append('title', archiveTitle.trim() || archiveFile.name);
      formData.append('import_mode', importMode);
      formData.append('baseline_version', headVersion || selectedVersion);

      const detail = await apiClient.importDraftArchive(domainId, formData);
      setLastImported(detail);
      setArchiveFile(null);
      setArchiveTitle('');
      onDraftImported(detail);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入归档包失败');
    } finally {
      setImportingArchive(false);
    }
  };

  const demoDraft = existingDetail?.draft ?? existingAssetDraftSummary;
  const textSamples = existingDetail?.draft?.text_samples ?? [];

  return (
    <section className="panel stack-md" aria-label="议题草稿与导入工作区">
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <div className="stack-sm">
          <h2 style={{ fontSize: '20px', fontWeight: 800 }}>
            {domainName} · 议题结果阅读与草稿导入
          </h2>
          <p className="meta-text prose-measure">
            议题草稿严格绑定正式发布版基线（当前 HEAD：{headVersion}），默认采用局部增量（subgraph_upsert）计算补丁，经结构门禁校验后进入审阅发版中心。
          </p>
        </div>
        <span className="tag mono">基线版本：{headVersion}</span>
      </div>

      {/* Existing Asset Demo Banner (rendered dynamically for any domain with an existing_asset draft) */}
      {demoDraft && (
        <article className="inner-box stack-md" data-testid="lfp-demo-banner">
          <div className="banner banner-warning">
            <div className="row-wrap">
              <strong>
                {demoDraft?.title ?? `${domainName} 议题示例草稿`}
              </strong>
              <span className="tag tag-selected mono">
                {demoDraft?.draft_label ?? 'V0.1'} / {demoDraft?.status ?? 'draft_for_audit'}
              </span>
              <span className="tag tag-copper">
                {demoDraft?.degradation_notice || '现成资产展示／非本轮自动抽取'}
              </span>
            </div>
            <span className="meta-text mono">
              绑定基线：{demoDraft?.baseline_version ?? headVersion}（与正式发布版分区显示）
            </span>
          </div>

          {loadingExisting ? (
            <p className="meta-text">正在加载议题示例文本到图谱样例…</p>
          ) : (
            <>
              {existingDetail?.draft?.topic_description && (
                <p className="prose-measure">
                  {existingDetail.draft.topic_description}
                </p>
              )}

              {textSamples.length > 0 && (
                <div className="stack-sm">
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <strong>正文到图谱抽取溯源样例 ({textSamples.length})</strong>
                    <button
                      type="button"
                      onClick={() => onOpenQaPaths()}
                    >
                      在多跳检索中走查路径
                    </button>
                  </div>
                  <div className="stack-sm">
                    {textSamples.map((sample, idx) => (
                      <div key={`${sample.doi}-${idx}`} className="evidence-card">
                        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                          <span className="tag mono">DOI: {sample.doi}</span>
                          <span className="meta-text">位置：{sample.location}</span>
                        </div>
                        <blockquote className="evidence-quote prose-measure">
                          {sample.quote}
                        </blockquote>
                        {sample.triples.length > 0 && (
                          <div className="row-wrap">
                            {sample.triples.map((tri, tIdx) => (
                              <span key={tIdx} className="tag mono">
                                {tri.join(' — ')}
                              </span>
                            ))}
                          </div>
                        )}
                        {sample.parameters && sample.parameters.length > 0 && (
                          <p className="meta-text">
                            提取指标：{sample.parameters.join('、')}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {demoDraft && (
                <div className="row-wrap">
                  <button
                    type="button"
                    onClick={() => onOpenReviewForDraft(demoDraft.draft_id)}
                  >
                    在审阅中心查看该草稿门禁与补丁
                  </button>
                  <a
                    className="btn-link"
                    href={getExportDraftHtmlUrl(domainId, demoDraft.draft_id)}
                  >
                    导出草稿离线 HTML
                  </a>
                </div>
              )}
            </>
          )}
        </article>
      )}

      <div className="two-col-layout">
        {/* Left: Archive / ZIP Import + Guidance */}
        <div className="stack-md">
          <div className="inner-box stack-sm">
            <h3 style={{ fontSize: '16px', fontWeight: 800 }}>合并语义说明</h3>
            <p className="meta-text prose-measure">
              <strong>局部增量（subgraph_upsert，默认）</strong>：仅对草稿内出现的编码计算新增与修改补丁，完整保留基线中未提及的其余 150+ 主干条目，淘汰旧项须在 <code>deprecate[]</code> 显式声明。
            </p>
            <p className="meta-text prose-measure">
              <strong>整包快照对账（full_snapshot）</strong>：逐码对比导入包与基线发布版，将基线未再出现的编码列为待确认废弃项，由负责人逐条核准。
            </p>
          </div>

          <form className="inner-box form-grid" onSubmit={handleImportArchive}>
            <h3 style={{ fontSize: '16px', fontWeight: 800 }}>导入外部导出包 (ZIP / JSON)</h3>
            <div className="field-group">
              <label className="field-label">议题名称（可选）</label>
              <input
                type="text"
                value={archiveTitle}
                onChange={(e) => setArchiveTitle(e.target.value)}
                placeholder="如：外部抽取包增量导入"
              />
            </div>
            <div className="field-group">
              <label className="field-label">选择导出包文件</label>
              <input
                type="file"
                accept=".zip,.json"
                onChange={(e) => setArchiveFile(e.target.files?.[0] ?? null)}
              />
            </div>
            <button type="submit" disabled={importingArchive}>
              {importingArchive ? '正在导入归档…' : '上传并对齐基线'}
            </button>
          </form>
        </div>

        {/* Right: JSON TopicDraftBundle Import Form */}
        <form
          className="inner-box form-grid"
          data-testid="draft-import-form"
          onSubmit={handleImportJson}
        >
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <h3 style={{ fontSize: '16px', fontWeight: 800 }}>导入议题草稿 JSON</h3>
            <span className="meta-text mono">绑定基线：{headVersion}</span>
          </div>

          <div className="row-wrap">
            <div className="field-group" style={{ flex: '2 1 220px' }}>
              <label className="field-label" htmlFor="draft-title-input">
                议题标题
              </label>
              <input
                id="draft-title-input"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="如：补充造粒工艺与粒度指标"
              />
            </div>
            <div className="field-group" style={{ flex: '1 1 110px' }}>
              <label className="field-label" htmlFor="draft-label-input">
                草稿标签
              </label>
              <input
                id="draft-label-input"
                type="text"
                value={draftLabel}
                onChange={(e) => setDraftLabel(e.target.value)}
                placeholder="V0.2"
              />
            </div>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="draft-desc-input">
              议题说明（可选）
            </label>
            <input
              id="draft-desc-input"
              type="text"
              value={topicDesc}
              onChange={(e) => setTopicDesc(e.target.value)}
              placeholder="简述本次增补或修订目标"
            />
          </div>

          <div className="field-group">
            <span className="field-label">导入合并语义</span>
            <div className="row-wrap">
              <button
                type="button"
                data-testid="import-mode-subgraph_upsert"
                className={importMode === 'subgraph_upsert' ? 'is-active' : ''}
                aria-pressed={importMode === 'subgraph_upsert'}
                onClick={() => setImportMode('subgraph_upsert')}
              >
                局部增量 (subgraph_upsert)
              </button>
              <button
                type="button"
                data-testid="import-mode-full_snapshot"
                className={importMode === 'full_snapshot' ? 'is-active' : ''}
                aria-pressed={importMode === 'full_snapshot'}
                onClick={() => setImportMode('full_snapshot')}
              >
                整包快照对账 (full_snapshot)
              </button>
            </div>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="draft-json-input">
              草稿 JSON 内容（支持 TopicDraftBundle 或 upserts 结构）
            </label>
            <textarea
              id="draft-json-input"
              data-testid="draft-json-input"
              className="mono"
              rows={12}
              value={jsonText}
              onChange={(e) => setJsonText(e.target.value)}
            />
          </div>

          {importError && (
            <div className="banner banner-error">
              <span className="wrap-anywhere">{importError}</span>
            </div>
          )}

          {lastImported && (
            <div
              className={`banner ${
                lastImported.gate_report.passed ? 'banner-success' : 'banner-warning'
              }`}
            >
              <div className="stack-sm">
                <strong>
                  草稿已入库：{lastImported.draft.title} ({lastImported.draft.draft_id})
                </strong>
                <span className="meta-text" style={{ color: 'inherit' }}>
                  结构门禁：{lastImported.gate_report.passed ? '通过' : '拦截'} · 错误{' '}
                  {lastImported.gate_report.error_count} / 警告{' '}
                  {lastImported.gate_report.warning_count} · 补丁变更{' '}
                  {lastImported.patch.entries.length} 项
                </span>
              </div>
              <div className="row-wrap">
                <button
                  type="button"
                  onClick={() => onOpenReviewForDraft(lastImported.draft.draft_id)}
                >
                  前往审阅与发版
                </button>
                <a
                  className="btn-link"
                  href={getExportDraftHtmlUrl(domainId, lastImported.draft.draft_id)}
                >
                  导出草稿离线 HTML
                </a>
              </div>
            </div>
          )}

          <div className="row-wrap">
            <button
              type="submit"
              data-testid="btn-import-draft-json"
              className="btn-primary"
              disabled={importingJson}
            >
              {importingJson ? '正在导入并校验…' : '导入草稿 JSON'}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
};
