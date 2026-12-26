import React from 'react';
import type { AgentCitation, AgentScope } from '../../types/ontology';
import { resolvePdfUnavailableMessage } from '../LiteratureReaderDrawer';
import { extractClaimSentenceForRef } from './citationClaimExtractor';

export const SAFE_HTTP_URL_RE = /^https?:\/\//i;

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

export function filterVisibleCitations(citations: AgentCitation[]): AgentCitation[] {
  return citations.filter((cite) => {
    const isWeb = cite.source_type === 'web' || cite.citation_type === 'web';
    if (isWeb) return Boolean(cite.url && SAFE_HTTP_URL_RE.test(cite.url.trim()));
    const hasPaperSource = Boolean(
      (cite.canonical_source_id || cite.source_id || cite.doi || '').trim(),
    );
    if (!hasPaperSource) return false;
    return !isPlaceholderSource(cite.source_id, cite.doi, cite.source_note);
  });
}

interface ChatEvidenceSidebarProps {
  activeCitations: AgentCitation[];
  activeAnswerContent?: string;
  hasAssistantTurn: boolean;
  highlightedRef: number | null;
  selectedScopes: AgentScope[];
  domainId: string;
  getDomainDisplayName: (domainId: string) => string;
  onOpenCitationLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
}

export const ChatEvidenceSidebar: React.FC<ChatEvidenceSidebarProps> = ({
  activeCitations,
  activeAnswerContent = '',
  hasAssistantTurn,
  highlightedRef,
  selectedScopes,
  domainId,
  getDomainDisplayName,
  onOpenCitationLiterature,
}) => {
  const visibleCitations = filterVisibleCitations(activeCitations);

  return (
    <aside
      className="chat-evidence-sidebar"
      data-testid="chat-evidence-sidebar"
      aria-label="本轮文献与网页出处"
    >
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <strong>本轮引用 ({visibleCitations.length})</strong>
      </div>

      <div className="chat-evidence-scroll" data-testid="agent-citations">
        {visibleCitations.length === 0 ? (
          <p className="meta-text" data-testid="qa-citations-empty-state">
            {hasAssistantTurn
              ? '本轮回答未引用本地文献或外部网页出处。'
              : '回答引用的本地论文/标准（支持查看解析段落与原版 PDF）及外部网页/学术检索链接将展示在此。'}
          </p>
        ) : (
          visibleCitations.map((cite, idx) => {
            const refNum = typeof cite.ref === 'number' && cite.ref >= 1 ? cite.ref : idx + 1;
            const isHighlighted = highlightedRef === refNum;
            const isWeb = cite.source_type === 'web' || cite.citation_type === 'web';
            const supportClaim =
              (cite.claim || '').trim() ||
              extractClaimSentenceForRef(activeAnswerContent, refNum);

            if (isWeb) {
              const safeUrl = (cite.url || '').trim();
              const webTitle = cite.title || cite.name || safeUrl;
              const webSnippet = (cite.snippet || cite.quote || '').trim();
              const webSourceLabel = (cite.source_label || '').trim() || '外部来源';
              return (
                <div
                  key={`web-${refNum}-${safeUrl}`}
                  id={`qa-citation-card-${refNum}`}
                  className={`evidence-anchor-item qa-citation-card is-web-card ${
                    isHighlighted ? 'is-highlighted' : ''
                  }`}
                  data-testid="qa-citation-item-web"
                >
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 180px' }}>
                      <span className="qa-cite-card-num" data-testid={`qa-cite-num-${refNum}`}>
                        [{refNum}]
                      </span>
                      <strong className="wrap-anywhere">{webTitle}</strong>
                    </div>
                    <span className="tag qa-tag-web-source" data-testid="qa-badge-web-source">
                      外部网页 / 学术检索
                    </span>
                  </div>

                  {supportClaim && (
                    <div
                      className="qa-citation-claim-box wrap-anywhere"
                      data-testid="qa-citation-claim"
                    >
                      <span className="qa-citation-claim-label">支撑结论：</span>
                      <span>{supportClaim}</span>
                    </div>
                  )}

                  <div className="row-wrap">
                    <span className="meta-text wrap-anywhere">{webSourceLabel}</span>
                    {cite.doi && (
                      <span className="meta-text wrap-anywhere">· DOI: {cite.doi}</span>
                    )}
                  </div>

                  {webSnippet && (
                    <div
                      className="evidence-summary wrap-anywhere"
                      data-testid="qa-citation-web-snippet"
                    >
                      {webSnippet}
                    </div>
                  )}

                  <div className="row-wrap">
                    <a
                      className="btn-link qa-external-link-btn"
                      data-testid="qa-web-citation-link"
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      打开原始链接 ↗
                    </a>
                  </div>
                </div>
              );
            }

            const effectiveSourceId = (
              cite.canonical_source_id ||
              cite.source_id ||
              ''
            ).trim();
            const cardTitle =
              cite.title || cite.source_title || cite.name || effectiveSourceId;
            const isVerbatim =
              cite.quote_kind === 'verbatim_quote' && Boolean((cite.quote || '').trim());
            const hasSummaryText = !isVerbatim && Boolean((cite.quote || '').trim());
            const citeDomainLabel = cite.domain_id
              ? getDomainDisplayName(cite.domain_id)
              : '';
            const canInspectSource =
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
                key={`lib-${refNum}-${cite.domain_id || ''}-${effectiveSourceId}-${cite.location || ''}`}
                id={`qa-citation-card-${refNum}`}
                className={`evidence-anchor-item qa-citation-card is-library-card ${
                  isHighlighted ? 'is-highlighted' : ''
                }`}
                data-source-id={effectiveSourceId}
                data-testid={
                  isVerbatim ? 'qa-citation-item-verbatim' : 'qa-citation-item-summary'
                }
              >
                <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 180px' }}>
                    <span className="qa-cite-card-num" data-testid={`qa-cite-num-${refNum}`}>
                      [{refNum}]
                    </span>
                    <strong className="wrap-anywhere" title={effectiveSourceId || undefined}>
                      {cardTitle}
                    </strong>
                  </div>
                  <div className="row-wrap">
                    <span
                      className="tag qa-tag-library-source"
                      data-testid="qa-badge-library-source"
                    >
                      本地文献
                    </span>
                    <span
                      className="tag"
                      data-testid={
                        isVerbatim ? 'qa-badge-verbatim-quote' : 'qa-badge-source-summary'
                      }
                    >
                      {isVerbatim ? '原文实证' : '页码定位'}
                    </span>
                  </div>
                </div>

                {supportClaim && (
                  <div
                    className="qa-citation-claim-box wrap-anywhere"
                    data-testid="qa-citation-claim"
                  >
                    <span className="qa-citation-claim-label">支撑结论：</span>
                    <span>{supportClaim}</span>
                  </div>
                )}

                <div className="row-wrap">
                  {(citeDomainLabel || cite.domain_id) && (
                    <span className="meta-text wrap-anywhere">
                      {citeDomainLabel || cite.domain_id}
                      {cite.version ? ` · ${cite.version}` : ''}
                    </span>
                  )}
                  {cite.doi && (
                    <span className="meta-text wrap-anywhere">· DOI: {cite.doi}</span>
                  )}
                </div>

                {(cite.location || cite.pdf_page) && (
                  <span
                    className="meta-text wrap-anywhere"
                    data-testid="qa-citation-location"
                  >
                    页码定位：{cite.location || `物理第 ${cite.pdf_page} 页`}
                    {cite.pdf_page &&
                    cite.location &&
                    !cite.location.includes(`${cite.pdf_page}`)
                      ? `（第 ${cite.pdf_page} 页）`
                      : ''}
                  </span>
                )}

                {isVerbatim ? (
                  <blockquote
                    className="evidence-quote wrap-anywhere"
                    data-testid="qa-citation-verbatim-quote"
                  >
                    “{cite.quote}”
                  </blockquote>
                ) : hasSummaryText ? (
                  <div
                    className="evidence-summary wrap-anywhere"
                    data-testid="qa-citation-summary-text"
                  >
                    {cite.quote}
                  </div>
                ) : null}

                {pdfUnavailableHint && canInspectSource && (
                  <span
                    className="meta-text wrap-anywhere"
                    data-testid="qa-citation-pdf-unavailable-hint"
                  >
                    {pdfUnavailableHint}
                  </span>
                )}

                {canInspectSource && (
                  <div className="row-wrap">
                    <button
                      type="button"
                      data-testid={`btn-view-paper-text-${effectiveSourceId}`}
                      data-citation-action="view-text"
                      onClick={() => onOpenCitationLiterature(cite, 'text')}
                    >
                      查看原文段落
                    </button>
                    <button
                      type="button"
                      data-testid={`btn-view-paper-pdf-${effectiveSourceId}`}
                      data-citation-action="view-pdf"
                      disabled={pdfExplicitlyUnavailable}
                      title={pdfUnavailableHint ?? '内嵌预览原版 PDF'}
                      onClick={() => onOpenCitationLiterature(cite, 'pdf')}
                    >
                      预览原版 PDF
                    </button>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
