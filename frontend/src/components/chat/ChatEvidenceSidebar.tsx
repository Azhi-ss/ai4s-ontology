import React from 'react';
import type { AgentCitation, AgentScope } from '../../types/ontology';
import { resolvePdfUnavailableMessage } from '../LiteratureReaderDrawer';

export function isPlaceholderSource(
  sourceId?: string,
  doi?: string | null,
  sourceNote?: string,
): boolean {
  if (doi && doi.trim()) return false;
  const raw = `${sourceId ?? ''} ${sourceNote ?? ''}`.trim();
  if (!raw) return true;
  return (
    /^S0$/i.test((sourceId ?? '').trim()) ||
    /^S0$/i.test((sourceNote ?? '').trim()) ||
    /项目语义建模方法|公共语义骨架|共性骨架/.test(raw)
  );
}

interface ChatEvidenceSidebarProps {
  activeCitations: AgentCitation[];
  selectedScopes: AgentScope[];
  domainId: string;
  getDomainDisplayName: (domainId: string) => string;
  onOpenCitationLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
}

export const ChatEvidenceSidebar: React.FC<ChatEvidenceSidebarProps> = ({
  activeCitations,
  selectedScopes,
  domainId,
  getDomainDisplayName,
  onOpenCitationLiterature,
  onLocateInAtlas,
}) => {
  return (
    <aside
      className="chat-evidence-sidebar"
      data-testid="chat-evidence-sidebar"
      aria-label="本轮引用概念与原文依据"
    >
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <strong>本轮引用 ({activeCitations.length})</strong>
      </div>

      <div className="chat-evidence-scroll" data-testid="agent-citations">
        {activeCitations.length === 0 ? (
          <p className="meta-text">
            回答中引用的本体概念、所属图谱与版本、原文引句与 DOI 将展示在此，支持点击跨图谱定位回图谱。
          </p>
        ) : (
          activeCitations.map((cite, idx) => {
            const hidePlaceholder = isPlaceholderSource(
              cite.source_id,
              cite.doi,
              cite.source_note,
            );
            const showQuote =
              Boolean(cite.quote) &&
              !(hidePlaceholder && /公共语义骨架|共性骨架/.test(cite.quote || ''));
            const isSummaryQuote =
              cite.quote_kind === 'source_summary' || cite.source_id === 'S0';
            const citeDomainLabel = cite.domain_id
              ? getDomainDisplayName(cite.domain_id)
              : '';
            const isLiteratureCard =
              cite.citation_type === 'literature' || !cite.code;
            const effectiveSourceId = (
              cite.canonical_source_id ||
              cite.source_id ||
              ''
            ).trim();
            const canInspectSource =
              !hidePlaceholder &&
              Boolean(effectiveSourceId) &&
              Boolean(cite.domain_id || selectedScopes[0]?.domain_id || domainId);
            const pdfExplicitlyUnavailable = cite.has_pdf === false;
            const pdfUnavailableHint = pdfExplicitlyUnavailable
              ? resolvePdfUnavailableMessage({
                  reason: cite.pdf_unavailable_reason,
                  sourceFormat: cite.source_format,
                })
              : null;
            return (
              <div
                key={`${cite.domain_id}-${cite.version}-${cite.code || effectiveSourceId}-${cite.location || ''}-${idx}`}
                className="evidence-anchor-item"
                data-testid={
                  showQuote
                    ? isSummaryQuote
                      ? 'qa-citation-item-summary'
                      : 'qa-citation-item-verbatim'
                    : 'qa-citation-item'
                }
              >
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <strong className="wrap-anywhere">{cite.name}</strong>
                  <div className="row-wrap">
                    {isLiteratureCard && (
                      <span className="tag" data-testid="qa-badge-literature-item">
                        文献原文
                      </span>
                    )}
                    {showQuote && (
                      <span
                        className={`tag ${isSummaryQuote ? 'tag-warning' : ''}`}
                        data-testid={
                          isSummaryQuote
                            ? 'qa-badge-source-summary'
                            : 'qa-badge-verbatim-quote'
                        }
                      >
                        {isSummaryQuote ? '来源摘要' : '原文引句'}
                      </span>
                    )}
                    <span className="tag">
                      {citeDomainLabel || cite.domain_id} · {cite.version}
                    </span>
                  </div>
                </div>
                {cite.code ? (
                  isLiteratureCard && cite.concept_name ? (
                    <span className="meta-text wrap-anywhere">
                      关联概念：{cite.concept_name} (
                      <span className="code-id">{cite.code}</span>)
                    </span>
                  ) : (
                    <span className="meta-text code-id wrap-anywhere">{cite.code}</span>
                  )
                ) : effectiveSourceId ? (
                  <span className="meta-text wrap-anywhere">{effectiveSourceId}</span>
                ) : null}
                {cite.definition && (
                  <p className="meta-text prose-measure">{cite.definition}</p>
                )}
                {cite.location && !hidePlaceholder && (
                  <span
                    className="meta-text wrap-anywhere"
                    data-testid="qa-citation-location"
                  >
                    位置：{cite.location}
                  </span>
                )}
                {showQuote &&
                  (isSummaryQuote ? (
                    <div
                      className="evidence-summary wrap-anywhere"
                      data-testid="qa-citation-summary-text"
                    >
                      {cite.quote}
                    </div>
                  ) : (
                    <blockquote
                      className="evidence-quote wrap-anywhere"
                      data-testid="qa-citation-verbatim-quote"
                    >
                      “{cite.quote}”
                    </blockquote>
                  ))}
                {!hidePlaceholder &&
                  (cite.doi || cite.source_id || cite.source_note) && (
                    <span className="meta-text wrap-anywhere">
                      来源：
                      {cite.source_title && cite.source_id
                        ? `${cite.source_id} · ${cite.source_title}`
                        : cite.doi && cite.source_id
                          ? `${cite.source_id} · ${cite.doi}`
                          : cite.source_id || cite.source_note}
                      {cite.source_title && cite.doi ? ` (${cite.doi})` : ''}
                    </span>
                  )}
                {pdfUnavailableHint && canInspectSource && (
                  <span
                    className="meta-text wrap-anywhere"
                    data-testid="qa-citation-pdf-unavailable-hint"
                  >
                    {pdfUnavailableHint}
                  </span>
                )}
                <div className="row-wrap">
                  {canInspectSource && (
                    <>
                      <button
                        type="button"
                        data-testid={`btn-view-paper-text-${cite.source_id}`}
                        data-citation-action="view-text"
                        onClick={() => onOpenCitationLiterature(cite, 'text')}
                      >
                        查看原文段落
                      </button>
                      <button
                        type="button"
                        data-testid={`btn-view-paper-pdf-${cite.source_id}`}
                        data-citation-action="view-pdf"
                        disabled={pdfExplicitlyUnavailable}
                        title={pdfUnavailableHint ?? '内嵌预览原版 PDF'}
                        onClick={() => onOpenCitationLiterature(cite, 'pdf')}
                      >
                        预览原版 PDF
                      </button>
                    </>
                  )}
                  {cite.code && (
                    <button
                      type="button"
                      data-testid={`btn-locate-in-atlas-${cite.code}`}
                      onClick={() =>
                        onLocateInAtlas(cite.code, cite.domain_id, cite.version)
                      }
                    >
                      在图谱中定位
                    </button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
