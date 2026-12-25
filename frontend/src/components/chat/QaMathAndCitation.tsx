import katex from 'katex';
import 'katex/contrib/mhchem';
import 'katex/dist/katex.min.css';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { AgentCitation } from '../../types/ontology';
import { SAFE_HTTP_URL_RE } from './ChatEvidenceSidebar';

export interface QaMathFormulaProps {
  tex: string;
  displayMode?: boolean;
}

/**
 * Publication-grade math & chemical formula component powered by KaTeX + mhchem.
 * Renders directly into a DOM ref with `trust: false` and `throwOnError: false` (zero raw HTML injection, zero white-screen crash).
 */
export const QaMathFormula: React.FC<QaMathFormulaProps> = ({
  tex,
  displayMode = false,
}) => {
  const hostRef = useRef<HTMLSpanElement | null>(null);

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    const cleanTex = (tex || '').trim();
    if (!cleanTex) {
      el.textContent = '';
      return;
    }
    try {
      katex.render(cleanTex, el, {
        displayMode,
        throwOnError: false,
        strict: 'ignore',
        trust: false,
        output: 'htmlAndMathml',
      });
    } catch {
      el.textContent = cleanTex;
    }
  }, [tex, displayMode]);

  if (displayMode) {
    return (
      <div className="qa-math-block" data-testid="qa-math-block">
        <span ref={hostRef} className="qa-math-block-inner" />
      </div>
    );
  }

  return (
    <span
      ref={hostRef}
      className="qa-math-inline"
      data-testid="qa-math-inline"
    />
  );
};

export interface QaCitationPopoverBadgeProps {
  refNum: number;
  citations: AgentCitation[];
  isHighlighted?: boolean;
  getDomainDisplayName?: (domainId: string) => string;
  onHighlightRef?: (refNum: number) => void;
  onOpenLiterature?: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
}

export const QaCitationPopoverBadge: React.FC<QaCitationPopoverBadgeProps> = ({
  refNum,
  citations,
  isHighlighted = false,
  getDomainDisplayName,
  onHighlightRef,
  onOpenLiterature,
}) => {
  const [open, setOpen] = useState(false);
  const [shiftPx, setShiftPx] = useState<number>(0);
  const [placeAbove, setPlaceAbove] = useState(false);
  const wrapRef = useRef<HTMLSpanElement | null>(null);
  const closeTimerRef = useRef<number | null>(null);

  const cite = useMemo(
    () => citations.find((c, idx) => (c.ref ?? idx + 1) === refNum),
    [citations, refNum],
  );

  const updatePlacement = () => {
    const el = wrapRef.current;
    if (!el || typeof window === 'undefined') return;
    const rect = el.getBoundingClientRect();
    const scrollHost = el.closest('.qa-reading-scroll, .qa-canvas-body');
    const hostRect = scrollHost
      ? scrollHost.getBoundingClientRect()
      : { left: 0, right: window.innerWidth, top: 0, bottom: window.innerHeight };

    const boundLeft = Math.max(8, hostRect.left + 8);
    const boundRight = Math.min(window.innerWidth - 8, hostRect.right - 8);
    const popW = Math.min(336, window.innerWidth - 24);
    const desiredLeft = rect.left + rect.width / 2 - popW / 2;
    const clampedLeft = Math.min(
      Math.max(boundLeft, desiredLeft),
      Math.max(boundLeft, boundRight - popW),
    );
    setShiftPx(Math.round(clampedLeft - rect.left));

    const spaceBelow = Math.min(window.innerHeight, hostRect.bottom) - rect.bottom;
    setPlaceAbove(rect.top - hostRect.top > 250 && spaceBelow < 230);
  };

  const handleEnter = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
    updatePlacement();
    setOpen(true);
  };

  const handleLeave = () => {
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false);
    }, 130);
  };

  useEffect(() => {
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, []);

  if (!cite) {
    return (
      <span
        className="qa-cite-ref is-pending"
        data-testid={`qa-inline-ref-${refNum}`}
      >
        [{refNum}]
      </span>
    );
  }

  const isWeb = cite.source_type === 'web' || cite.citation_type === 'web';
  const safeUrl =
    isWeb && cite.url && SAFE_HTTP_URL_RE.test(cite.url.trim())
      ? cite.url.trim()
      : '';
  const sourceId = (cite.canonical_source_id || cite.source_id || '').trim();
  const title = cite.title || cite.source_title || cite.name || sourceId || safeUrl;
  const isVerbatim =
    !isWeb && cite.quote_kind === 'verbatim_quote' && Boolean((cite.quote || '').trim());
  const excerpt = (isWeb ? cite.snippet || cite.quote : cite.quote)?.trim() || '';

  const domainLabel = cite.domain_id
    ? getDomainDisplayName
      ? getDomainDisplayName(cite.domain_id)
      : cite.domain_id
    : '';
  const metaLine = isWeb
    ? [cite.source_label || '外部检索来源', cite.doi ? `DOI: ${cite.doi}` : null]
        .filter(Boolean)
        .join(' · ')
    : [
        domainLabel ? `${domainLabel}${cite.version ? ` · ${cite.version}` : ''}` : null,
        sourceId || null,
        cite.location || (cite.pdf_page ? `物理第 ${cite.pdf_page} 页` : null),
      ]
        .filter(Boolean)
        .join(' · ');

  return (
    <span
      ref={wrapRef}
      className="qa-cite-popover-anchor"
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
      onFocusCapture={handleEnter}
      onBlurCapture={handleLeave}
    >
      {isWeb && safeUrl ? (
        <a
          className={`qa-cite-ref is-web ${isHighlighted ? 'is-active' : ''}`}
          data-testid={`qa-inline-ref-${refNum}`}
          href={safeUrl}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`引用 [${refNum}] 外部检索：${title}`}
          onClick={() => onHighlightRef?.(refNum)}
        >
          [{refNum}]
        </a>
      ) : (
        <button
          type="button"
          className={`qa-cite-ref is-library ${isHighlighted ? 'is-active' : ''}`}
          data-testid={`qa-inline-ref-${refNum}`}
          aria-label={`引用 [${refNum}] 馆藏文献：${title}`}
          onClick={(e) => {
            e.stopPropagation();
            onHighlightRef?.(refNum);
            if (!isWeb && onOpenLiterature && sourceId) {
              onOpenLiterature(cite, 'text');
            }
          }}
        >
          [{refNum}]
        </button>
      )}

      {open && (
        <span
          role="tooltip"
          data-testid={`qa-cite-popover-${refNum}`}
          style={{ '--qa-pop-shift': `${shiftPx}px` } as React.CSSProperties}
          className={`qa-cite-popover ${placeAbove ? 'place-above' : 'place-below'}`}
          onMouseEnter={handleEnter}
          onMouseLeave={handleLeave}
        >
          <span className="qa-cite-popover-head">
            <span className={`qa-cite-popover-num ${isWeb ? 'is-web' : ''}`}>
              [{refNum}]
            </span>
            <span className={`qa-source-pill ${isWeb ? 'is-web' : 'is-library'}`}>
              {isWeb ? '外部检索' : '馆藏文献'}
            </span>
            {!isWeb && (
              <span className="qa-source-pill is-neutral">
                {isVerbatim ? '原文引句' : '来源摘要'}
              </span>
            )}
            {cite.doi && !isWeb && (
              <span className="qa-cite-popover-doi">DOI: {cite.doi}</span>
            )}
          </span>

          <strong className="qa-cite-popover-title">{title}</strong>
          {metaLine && <span className="qa-cite-popover-meta">{metaLine}</span>}

          {excerpt && (
            <span className="qa-cite-popover-quote">
              {isVerbatim ? `“${excerpt}”` : excerpt}
            </span>
          )}

          <span className="qa-cite-popover-actions">
            {!isWeb && onOpenLiterature && sourceId && (
              <>
                <button
                  type="button"
                  className="qa-popover-action-btn"
                  data-testid={`qa-popover-open-text-${refNum}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    setOpen(false);
                    onHighlightRef?.(refNum);
                    onOpenLiterature(cite, 'text');
                  }}
                >
                  查看原文段落
                </button>
                {cite.has_pdf !== false && (
                  <button
                    type="button"
                    className="qa-popover-action-btn"
                    data-testid={`qa-popover-open-pdf-${refNum}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      setOpen(false);
                      onHighlightRef?.(refNum);
                      onOpenLiterature(cite, 'pdf');
                    }}
                  >
                    预览原版 PDF
                  </button>
                )}
              </>
            )}

            {isWeb && safeUrl && (
              <a
                href={safeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="qa-popover-action-link"
                data-testid={`qa-popover-open-web-${refNum}`}
                onClick={() => setOpen(false)}
              >
                打开外部链接 ↗
              </a>
            )}
          </span>
        </span>
      )}
    </span>
  );
};
