import React from 'react';
import type { EvidenceAnchor, LiteratureOpenRequest } from '../../types/ontology';

interface BuilderQuoteButtonProps {
  code: string;
  domainId: string;
  sessionId: string;
  anchor: EvidenceAnchor;
  quoteIndex: number;
  maxChars?: number;
  testIdPrefix?: string;
  compact?: boolean;
  labelPrefix?: string;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
}

export const BuilderQuoteButton: React.FC<BuilderQuoteButtonProps> = ({
  code,
  domainId,
  sessionId,
  anchor,
  quoteIndex,
  maxChars = 140,
  testIdPrefix = 'btn-builder-quote',
  compact = false,
  labelPrefix = '原文引句',
  onOpenLiterature,
}) => {
  const testId =
    quoteIndex === 0 ? `${testIdPrefix}-${code}` : `${testIdPrefix}-${code}-${quoteIndex}`;

  return (
    <button
      type="button"
      className={`builder-quote-btn ${compact ? 'layered-quote-btn' : ''}`}
      data-testid={testId}
      onClick={() =>
        onOpenLiterature({
          domainId: domainId || 'pending_cold_start',
          sourceId: anchor.source_id,
          sessionId,
          location: anchor.location,
          quote: anchor.quote,
          quoteKind: anchor.quote_kind,
        })
      }
    >
      <span className="meta-text">
        {labelPrefix} ({anchor.source_id}
        {anchor.location ? ` · ${anchor.location}` : ''})：
      </span>
      <span className="wrap-anywhere">
        “{anchor.quote.slice(0, maxChars)}
        {anchor.quote.length > maxChars ? '…' : ''}”
      </span>
    </button>
  );
};
