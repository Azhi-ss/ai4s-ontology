import React from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type LiteratureOpenRequest,
  type ModuleMaturityItem,
  type OntologyBundle,
  type ProcessStageId,
  type SourceRecord,
  type UnifiedTermItem,
} from '../../types/ontology';
import { formatAtlasModuleLabel, stripModulePrefix } from '../termHelpers';

interface AtlasTermInspectorProps {
  bundle: OntologyBundle;
  domainId: string;
  sessionId?: string;
  draftStatusBanner?: React.ReactNode;
  activeTerm: UnifiedTermItem | null;
  activeStages: ProcessStageId[];
  primaryAtlasModule?: AtlasModuleId | null;
  assignedAtlasModules?: AtlasModuleId[];
  moduleMaturity?: ModuleMaturityItem[];
  termByCode: Map<string, UnifiedTermItem>;
  sourceMap: Map<string, SourceRecord>;
  onSelectCode: (code: string) => void;
  onProposeFromNode?: (term: UnifiedTermItem, stages: ProcessStageId[]) => void;
  onAskFromNode?: (term: UnifiedTermItem) => void;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
  hasFilteredTerms?: boolean;
}

export const AtlasTermInspector: React.FC<AtlasTermInspectorProps> = ({
  bundle,
  domainId,
  sessionId,
  draftStatusBanner,
  activeTerm,
  activeStages,
  primaryAtlasModule = null,
  assignedAtlasModules = [],
  moduleMaturity = [],
  termByCode,
  sourceMap,
  onSelectCode,
  onProposeFromNode,
  onAskFromNode,
  onOpenLiterature,
  hasFilteredTerms = true,
}) => {
  const orderedAtlasModules: AtlasModuleId[] = primaryAtlasModule
    ? [
        primaryAtlasModule,
        ...assignedAtlasModules.filter((m) => m !== primaryAtlasModule),
      ]
    : assignedAtlasModules;
  const primaryMaturity = primaryAtlasModule
    ? moduleMaturity.find((m) => m.module_id === primaryAtlasModule) ?? null
    : null;
  return (
    <aside
      className="atlas-detail-panel"
      data-testid="atlas-detail-panel"
      aria-label="节点详情"
    >
      {activeTerm ? (
        <div className="detail-scroll">
          {draftStatusBanner}
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <div style={{ minWidth: 0 }}>
              <h2 style={{ fontSize: '16px', fontWeight: 700 }}>{activeTerm.name}</h2>
              <p className="meta-text code-id wrap-anywhere">{activeTerm.code}</p>
            </div>
            <div className="row-wrap">
              {onAskFromNode && (
                <button
                  type="button"
                  data-testid="btn-ask-from-node"
                  onClick={() => onAskFromNode(activeTerm)}
                >
                  就该节点提问
                </button>
              )}
              {onProposeFromNode && (
                <button
                  type="button"
                  data-testid="btn-propose-from-node"
                  onClick={() => onProposeFromNode(activeTerm, activeStages)}
                >
                  针对节点提改
                </button>
              )}
            </div>
          </div>

          <div className="row-wrap">
            <span className="tag">
              {activeTerm.kind === 'entity'
                ? '实体'
                : activeTerm.kind === 'relation'
                  ? '关系'
                  : activeTerm.kind === 'attribute'
                    ? '属性'
                    : '指标'}
            </span>
            <span className="tag">
              模块：{stripModulePrefix(activeTerm.module) || bundle.domain_name || bundle.domain_id}
            </span>
            {activeTerm.adoption_status && (
              <span
                className={`tag ${
                  activeTerm.adoption_status.includes('candidate') ||
                  activeTerm.adoption_status.includes('候选')
                    ? 'tag-warning'
                    : 'tag-success'
                }`}
              >
                {activeTerm.adoption_status}
              </span>
            )}
            {activeTerm.lifecycle_status === 'deprecated' && (
              <span className="tag tag-error">
                已废弃{activeTerm.replaced_by ? ` → ${activeTerm.replaced_by}` : ''}
              </span>
            )}
            {orderedAtlasModules.map((modId, idx) => {
              const isOntic = ATLAS_V1_MODULE_MAP[modId]?.domain === 'ontic';
              return (
                <span
                  key={modId}
                  data-testid={
                    idx === 0
                      ? 'atlas-inspector-module-badge'
                      : `atlas-inspector-module-badge-${modId}`
                  }
                  className={`atlas-mod-badge ${isOntic ? 'is-ontic' : 'is-epistemic'}`}
                  title={ATLAS_V1_MODULE_MAP[modId]?.shortDesc}
                >
                  {formatAtlasModuleLabel(modId)}
                </span>
              );
            })}
            {primaryMaturity && (
              <span
                className="tag tag-selected"
                data-testid="atlas-inspector-partition-maturity"
                title={
                  primaryMaturity.reviewer
                    ? `最近审定人：${primaryMaturity.reviewer}`
                    : undefined
                }
              >
                {primaryMaturity.maturity_label} · {primaryMaturity.term_count} 项
              </span>
            )}
          </div>

          <div className="detail-section prose-measure">
            <span className="field-label">定义</span>
            <p>{activeTerm.definition || '暂无定义说明'}</p>
          </div>

          {activeTerm.why_needed && (
            <div className="detail-section prose-measure">
              <span className="field-label">建模理由</span>
              <p className="meta-text" style={{ color: 'var(--text-primary)' }}>
                {stripModulePrefix(activeTerm.why_needed)}
              </p>
            </div>
          )}

          {activeTerm.kind === 'entity' && activeTerm.parent && (
            <div className="detail-section">
              <span className="field-label">父类继承</span>
              <div className="row-wrap">
                <button type="button" onClick={() => onSelectCode(activeTerm.parent!)}>
                  {termByCode.get(activeTerm.parent)?.name ?? activeTerm.parent} (
                  {activeTerm.parent})
                </button>
              </div>
            </div>
          )}

          {activeTerm.kind === 'relation' && (
            <div className="detail-section">
              <span className="field-label">关系端点约束</span>
              <p className="meta-text">起点：{activeTerm.source.join(', ') || '无'}</p>
              <p className="meta-text">终点：{activeTerm.target.join(', ') || '无'}</p>
            </div>
          )}

          {activeTerm.kind === 'attribute' && (
            <div className="detail-section">
              <span className="field-label">数据类型与宿主</span>
              <p className="meta-text code-id">datatype: {activeTerm.datatype}</p>
              <p className="meta-text">宿主：{activeTerm.owners.join(', ') || '无'}</p>
            </div>
          )}

          {activeTerm.kind === 'parameter' && (
            <div className="detail-section">
              <span className="field-label">计量单位与宿主</span>
              <p className="meta-text">单位：{activeTerm.units.join(', ') || '未标注'}</p>
              <p className="meta-text">宿主：{activeTerm.owners.join(', ') || '无'}</p>
            </div>
          )}

          {activeTerm.iri && (
            <div className="detail-section">
              <span className="field-label">IRI 与对齐</span>
              <p className="meta-text code-id wrap-anywhere">{activeTerm.iri}</p>
              {activeTerm.emmo_refs.length > 0 && (
                <p className="meta-text code-id wrap-anywhere">
                  EMMO: {activeTerm.emmo_refs.join(', ')}
                </p>
              )}
            </div>
          )}

          <div className="detail-section" data-testid="atlas-evidence-section">
            <span className="field-label">
              证据锚点 ({activeTerm.evidence?.length ?? 0})
            </span>
            {activeTerm.evidence && activeTerm.evidence.length > 0 ? (
              activeTerm.evidence.map((ev, idx) => {
                const src = sourceMap.get(ev.source_id);
                const isSummary =
                  ev.quote_kind === 'source_summary' || ev.source_id === 'S0';
                return (
                  <div
                    key={`${ev.source_id}-${idx}`}
                    className="stack-sm"
                    data-testid={
                      isSummary ? 'evidence-item-summary' : 'evidence-item-verbatim'
                    }
                  >
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <div className="row-wrap">
                        <strong style={{ fontSize: '12px' }}>
                          {stripModulePrefix(src?.name) || ev.source_id}
                        </strong>
                        <span
                          className={`tag ${isSummary ? 'tag-warning' : ''}`}
                          data-testid={
                            isSummary ? 'badge-source-summary' : 'badge-verbatim-quote'
                          }
                        >
                          {isSummary ? '来源摘要' : '原文引句'}
                        </span>
                      </div>
                      {(ev.doi || src?.doi) && (
                        <span className="meta-text">DOI: {ev.doi || src?.doi}</span>
                      )}
                    </div>
                    {ev.location && (
                      <span className="meta-text" data-testid="evidence-location">
                        位置：{stripModulePrefix(ev.location)}
                      </span>
                    )}
                    {(ev.modeling_reason || ev.role) && (
                      <span
                        className="meta-text wrap-anywhere"
                        data-testid="evidence-modeling-reason"
                      >
                        角色与理由：{stripModulePrefix(ev.modeling_reason || ev.role)}
                      </span>
                    )}
                    {ev.quote ? (
                      isSummary ? (
                        <div
                          className="evidence-summary wrap-anywhere"
                          data-testid="evidence-summary-text"
                        >
                          {stripModulePrefix(ev.quote)}
                        </div>
                      ) : (
                        <blockquote
                          className="evidence-quote wrap-anywhere"
                          data-testid="evidence-verbatim-quote"
                        >
                          “{ev.quote}”
                        </blockquote>
                      )
                    ) : (
                      <span className="meta-text">（无连续原文引句）</span>
                    )}
                    {ev.source_id && ev.source_id !== 'S0' && (
                      <div className="row-wrap">
                        <button
                          type="button"
                          data-testid={`atlas-btn-view-text-${ev.source_id}`}
                          onClick={() =>
                            onOpenLiterature({
                              domainId: bundle.domain_id || domainId || 'pending_cold_start',
                              sourceId: ev.source_id,
                              sessionId,
                              location: ev.location,
                              quote: ev.quote,
                              quoteKind: ev.quote_kind,
                              initialTab: 'text',
                              fallbackTitle: src?.name ?? null,
                              fallbackDoi: ev.doi ?? src?.doi ?? null,
                            })
                          }
                        >
                          查看原文段落
                        </button>
                        <button
                          type="button"
                          data-testid={`atlas-btn-view-pdf-${ev.source_id}`}
                          onClick={() =>
                            onOpenLiterature({
                              domainId: bundle.domain_id || domainId || 'pending_cold_start',
                              sourceId: ev.source_id,
                              sessionId,
                              location: ev.location,
                              quote: ev.quote,
                              quoteKind: ev.quote_kind,
                              initialTab: 'pdf',
                              fallbackTitle: src?.name ?? null,
                              fallbackDoi: ev.doi ?? src?.doi ?? null,
                            })
                          }
                        >
                          预览原版 PDF
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            ) : (
              <p className="meta-text">
                {activeTerm.source_note
                  ? `来源摘记：${activeTerm.source_note}`
                  : '暂无绑定来源文献的连续原文引句。'}
              </p>
            )}
          </div>
        </div>
      ) : (
        <div className="detail-scroll">
          <p className="meta-text" data-testid="atlas-empty-inspector">
            {hasFilteredTerms
              ? '未选中节点 — 点击图谱中的任意节点或左侧概念目录，即可查看词项定义、继承链与文献证据。'
              : '当前筛选条件下无匹配词项，已清空详情面板；请切换模块或调整搜索条件。'}
          </p>
        </div>
      )}
    </aside>
  );
};
