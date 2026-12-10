import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiClient, getLiteraturePdfUrl } from '../api/client';
import type {
  LiteratureBlock,
  LiteratureDetailResponse,
  LiteratureOpenRequest,
} from '../types/ontology';

interface LiteratureReaderDrawerProps {
  request: LiteratureOpenRequest | null;
  domainDisplayName?: string;
  onClose: () => void;
}

interface UnalignedFallbackDetail {
  source_id: string;
  code_number?: string;
  title?: string;
  doi?: string | null;
  message: string;
}

const LARGE_DOC_WINDOW_RADIUS = 30;

export function resolvePdfUnavailableMessage(opts: {
  reason?: string | null;
  sourceFormat?: 'XML' | 'PDF' | 'HTML' | 'OTHER' | null;
}): string {
  if (opts.reason && opts.reason.trim()) {
    return opts.reason.trim();
  }
  if (opts.sourceFormat === 'XML') {
    return '该文献为 XML 全文入库，请查看解析原文';
  }
  return '论文库未随包提供原版 PDF，请查看解析原文';
}

function renderHighlightedParagraph(text: string, highlightQuote?: string | null): React.ReactNode {
  const needle = (highlightQuote ?? '').trim();
  if (!needle || needle.length < 4) {
    return text;
  }
  const idx = text.toLowerCase().indexOf(needle.toLowerCase());
  if (idx < 0) {
    return text;
  }
  const before = text.slice(0, idx);
  const matched = text.slice(idx, idx + needle.length);
  const after = text.slice(idx + needle.length);
  return (
    <>
      {before}
      <mark className="lit-quote-mark" data-testid="lit-quote-highlight">
        {matched}
      </mark>
      {after}
    </>
  );
}

export const LiteratureReaderDrawer: React.FC<LiteratureReaderDrawerProps> = ({
  request,
  domainDisplayName,
  onClose,
}) => {
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<LiteratureDetailResponse | null>(null);
  const [unalignedInfo, setUnalignedInfo] = useState<UnalignedFallbackDetail | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'text' | 'pdf'>('text');
  const [selectedSectionIdx, setSelectedSectionIdx] = useState<string>('all');
  const [showAllLargeDoc, setShowAllLargeDoc] = useState<boolean>(false);

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const targetBlockRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!request) return undefined;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [request, onClose]);

  useEffect(() => {
    if (!request) {
      setDetail(null);
      setUnalignedInfo(null);
      setErrorMsg(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setDetail(null);
    setUnalignedInfo(null);
    setErrorMsg(null);
    setSelectedSectionIdx('all');
    setShowAllLargeDoc(false);
    setActiveTab(request.initialTab === 'pdf' ? 'pdf' : 'text');

    const queryQuote =
      request.quoteKind === 'source_summary' ? undefined : request.quote;

    apiClient
      .getLiteratureDetail(request.domainId, request.sourceId, {
        location: request.location,
        quote: queryQuote,
        sessionId: request.sessionId,
      })
      .then((res) => {
        if (cancelled) return;
        setDetail(res);
        if (request.initialTab === 'pdf' && res.has_pdf) {
          setActiveTab('pdf');
        } else {
          setActiveTab('text');
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && typeof err.detail === 'object' && err.detail !== null) {
          const inner =
            'detail' in err.detail &&
            typeof (err.detail as { detail: unknown }).detail === 'object' &&
            (err.detail as { detail: unknown }).detail !== null
              ? ((err.detail as { detail: Record<string, unknown> }).detail)
              : (err.detail as Record<string, unknown>);
          if (inner.code === 'unaligned_not_bundled') {
            setUnalignedInfo({
              source_id: String(inner.source_id ?? request.sourceId),
              code_number: typeof inner.code_number === 'string' ? inner.code_number : undefined,
              title:
                typeof inner.title === 'string'
                  ? inner.title
                  : request.fallbackTitle ?? undefined,
              doi:
                typeof inner.doi === 'string'
                  ? inner.doi
                  : request.fallbackDoi ?? null,
              message: String(inner.message ?? err.message),
            });
            return;
          }
        }
        setErrorMsg(err instanceof Error ? err.message : '读取文献原文失败');
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [request]);

  // Auto-scroll highlighted paragraph into center view once blocks render in text tab
  useEffect(() => {
    if (activeTab !== 'text' || !detail || detail.target_block_index == null) return;
    const timer = window.setTimeout(() => {
      targetBlockRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [activeTab, detail, showAllLargeDoc, selectedSectionIdx]);

  const effectivePdfPage = useMemo<number | null>(() => {
    if (detail?.target_pdf_page && detail.target_pdf_page >= 1) {
      return detail.target_pdf_page;
    }
    if (request?.pdfPage && request.pdfPage >= 1) {
      return request.pdfPage;
    }
    return null;
  }, [detail, request]);

  const pdfPreviewUrl = useMemo<string | null>(() => {
    if (!request || !detail?.has_pdf) return null;
    return getLiteraturePdfUrl(request.domainId, detail.source_id, {
      sessionId: request.sessionId,
      page: effectivePdfPage,
    });
  }, [request, detail, effectivePdfPage]);

  const displayedBlocks = useMemo<{
    blocks: LiteratureBlock[];
    windowed: boolean;
    hiddenBefore: number;
    hiddenAfter: number;
  }>(() => {
    const all = detail?.blocks ?? [];
    if (all.length === 0) {
      return { blocks: [], windowed: false, hiddenBefore: 0, hiddenAfter: 0 };
    }
    if (selectedSectionIdx !== 'all') {
      const secIdx = Number(selectedSectionIdx);
      const sec = detail?.toc?.[secIdx];
      if (sec) {
        return {
          blocks: all.slice(sec.start_block, sec.end_block + 1),
          windowed: false,
          hiddenBefore: sec.start_block,
          hiddenAfter: Math.max(0, all.length - 1 - sec.end_block),
        };
      }
    }
    if (!showAllLargeDoc && all.length > LARGE_DOC_WINDOW_RADIUS * 3) {
      const center = detail?.target_block_index ?? 0;
      const start = Math.max(0, center - LARGE_DOC_WINDOW_RADIUS);
      const end = Math.min(all.length, center + LARGE_DOC_WINDOW_RADIUS + 1);
      return {
        blocks: all.slice(start, end),
        windowed: true,
        hiddenBefore: start,
        hiddenAfter: Math.max(0, all.length - end),
      };
    }
    return { blocks: all, windowed: false, hiddenBefore: 0, hiddenAfter: 0 };
  }, [detail, selectedSectionIdx, showAllLargeDoc]);

  if (!request) return null;

  const titleText =
    detail?.title ||
    unalignedInfo?.title ||
    request.fallbackTitle ||
    request.sourceId;
  const doiText = detail?.doi ?? unalignedInfo?.doi ?? request.fallbackDoi ?? null;
  const locationDisplay = detail?.matched_location || request.location || null;
  const pdfUnavailableMessage =
    detail && !detail.has_pdf
      ? resolvePdfUnavailableMessage({
          reason: detail.pdf_unavailable_reason,
          sourceFormat: detail.source_format,
        })
      : null;

  const handleJumpToTarget = () => {
    setSelectedSectionIdx('all');
    window.setTimeout(() => {
      targetBlockRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 30);
  };

  return (
    <div
      className="drawer-backdrop"
      role="presentation"
      data-testid="literature-drawer-backdrop"
      onClick={onClose}
    >
      <div
        className="drawer-panel literature-drawer-panel"
        data-testid="literature-reader-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="论文原文与原版 PDF 阅读面板"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header: Title, Identifiers, and Close */}
        <div className="lit-drawer-header">
          <div className="row-wrap" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
            <div className="stack-sm" style={{ flex: '1 1 280px', minWidth: 0 }}>
              <h2
                className="wrap-anywhere"
                data-testid="lit-drawer-title"
                style={{ fontSize: '16px', lineHeight: '22px', fontWeight: 700 }}
              >
                {titleText}
              </h2>
              <div className="row-wrap">
                {domainDisplayName && <span className="tag">{domainDisplayName}</span>}
                <span className="tag" data-testid="lit-drawer-source-id">
                  {detail?.source_id ?? request.sourceId}
                </span>
                {detail?.code_number && detail.code_number !== detail.source_id && (
                  <span className="tag">{detail.code_number}</span>
                )}
                {detail?.source_format && (
                  <span className="tag" data-testid="lit-drawer-format">
                    {detail.source_format} 入库
                  </span>
                )}
                {doiText && (
                  <span className="meta-text wrap-anywhere" data-testid="lit-drawer-doi">
                    DOI: {doiText}
                  </span>
                )}
              </div>
            </div>
            <button
              type="button"
              data-testid="btn-close-lit-drawer"
              onClick={onClose}
            >
              关闭原文
            </button>
          </div>

          {locationDisplay && (
            <div className="lit-location-bar" data-testid="lit-drawer-location">
              <span className="meta-text wrap-anywhere">
                引用定位：<strong style={{ color: 'var(--text-primary)' }}>{locationDisplay}</strong>
                {effectivePdfPage ? `（物理第 ${effectivePdfPage} 页）` : ''}
              </span>
              {activeTab === 'text' && detail?.target_block_index != null && (
                <button
                  type="button"
                  data-testid="btn-lit-jump-target"
                  onClick={handleJumpToTarget}
                >
                  跳至命中段落
                </button>
              )}
            </div>
          )}

          {/* Mode Tabs: Parsed Text vs Embedded Original PDF */}
          {detail && (
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <div className="row-wrap" role="tablist" aria-label="文献预览视图切换">
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'text'}
                  data-testid="btn-lit-tab-text"
                  className={activeTab === 'text' ? 'is-selected' : ''}
                  onClick={() => setActiveTab('text')}
                >
                  原文段落 ({detail.total_blocks})
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'pdf'}
                  data-testid="btn-lit-tab-pdf"
                  className={activeTab === 'pdf' ? 'is-selected' : ''}
                  disabled={!detail.has_pdf}
                  title={pdfUnavailableMessage ?? '切换至内嵌原版 PDF 预览'}
                  onClick={() => {
                    if (detail.has_pdf) setActiveTab('pdf');
                  }}
                >
                  {effectivePdfPage
                    ? `原版 PDF (第 ${effectivePdfPage} 页)`
                    : '原版 PDF'}
                </button>
              </div>

              {detail.has_pdf && pdfPreviewUrl ? (
                <a
                  className="btn-link"
                  data-testid="link-open-pdf-new-tab"
                  href={pdfPreviewUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  新窗口打开 PDF
                </a>
              ) : pdfUnavailableMessage ? (
                <span
                  className="meta-text wrap-anywhere"
                  data-testid="lit-pdf-unavailable-note"
                >
                  {pdfUnavailableMessage}
                </span>
              ) : null}
            </div>
          )}
        </div>

        {/* Body */}
        {loading && (
          <div className="subtle-region" data-testid="lit-loading-state">
            <p className="meta-text">正在加载文献解析段落…</p>
          </div>
        )}

        {errorMsg && (
          <div className="banner banner-error" data-testid="lit-error-banner" role="alert">
            <span className="wrap-anywhere">{errorMsg}</span>
          </div>
        )}

        {unalignedInfo && (
          <div
            className="subtle-region stack-sm"
            data-testid="lit-empty-parsed-state"
          >
            <strong>该文献未随本地论文库收录全文原件</strong>
            <p className="meta-text prose-measure wrap-anywhere">{unalignedInfo.message}</p>
            {request.quote && (
              <div className="evidence-summary wrap-anywhere">
                当前本体记录摘要：{request.quote}
              </div>
            )}
          </div>
        )}

        {detail && activeTab === 'text' && (
          <div
            ref={scrollContainerRef}
            className="lit-reader-body"
            data-testid="lit-parsed-reader"
          >
            {!detail.has_parsed_text || detail.blocks.length === 0 ? (
              <div
                className="subtle-region stack-sm"
                data-testid="lit-empty-parsed-state"
              >
                <strong>该文献暂无可提取的结构化解析文本</strong>
                <p className="meta-text prose-measure wrap-anywhere">
                  {detail.availability_note ||
                    detail.unreadable_reason ||
                    '该原件可能为扫描版图像 PDF 或未包含文本层。'}
                </p>
                {detail.has_pdf && (
                  <div>
                    <button
                      type="button"
                      data-testid="btn-empty-switch-to-pdf"
                      onClick={() => setActiveTab('pdf')}
                    >
                      预览原版 PDF
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <>
                {detail.toc.length > 1 && (
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <select
                      className="lit-section-select"
                      aria-label="按章节或物理页跳转"
                      data-testid="lit-section-select"
                      value={selectedSectionIdx}
                      onChange={(e) => setSelectedSectionIdx(e.target.value)}
                      style={{ flex: '1 1 240px', maxWidth: '100%' }}
                    >
                      <option value="all">
                        {displayedBlocks.windowed
                          ? `命中位置前后上下文（共 ${detail.total_blocks} 段）`
                          : `全部章节与段落（共 ${detail.total_blocks} 段）`}
                      </option>
                      {detail.toc.map((sec, sIdx) => (
                        <option key={`${sec.section_title}-${sIdx}`} value={String(sIdx)}>
                          {sec.section_title} ({sec.para_range})
                        </option>
                      ))}
                    </select>
                    {displayedBlocks.windowed && (
                      <button
                        type="button"
                        data-testid="btn-lit-load-all-blocks"
                        onClick={() => setShowAllLargeDoc(true)}
                      >
                        展开整篇全文 ({detail.total_blocks} 段)
                      </button>
                    )}
                  </div>
                )}

                {displayedBlocks.windowed && displayedBlocks.hiddenBefore > 0 && (
                  <p className="meta-text">
                    前略 {displayedBlocks.hiddenBefore} 段（可从上方目录切换章节或点击「展开整篇全文」）
                  </p>
                )}

                <div className="lit-blocks-list" data-testid="lit-blocks-list">
                  {displayedBlocks.blocks.map((blk, idx) => {
                    const prevSec =
                      idx > 0 ? displayedBlocks.blocks[idx - 1].section_title : null;
                    const showSectionHeading = blk.section_title !== prevSec;
                    const isTarget =
                      blk.is_target === true ||
                      (detail.target_block_index != null &&
                        blk.block_index === detail.target_block_index);
                    return (
                      <React.Fragment key={blk.block_index}>
                        {showSectionHeading && (
                          <h3 className="lit-section-heading wrap-anywhere">
                            {blk.section_title}
                          </h3>
                        )}
                        <div
                          ref={isTarget ? targetBlockRef : undefined}
                          className={`lit-para-block ${isTarget ? 'is-highlighted' : ''}`}
                          data-block-index={blk.block_index}
                          data-testid={
                            isTarget ? 'lit-block-highlighted' : 'lit-block-item'
                          }
                        >
                          <div className="lit-para-meta">
                            <span style={{ fontWeight: 600 }}>{blk.para_label}</span>
                            {blk.pdf_page != null && (
                              <span className="meta-text">第 {blk.pdf_page} 页</span>
                            )}
                            {isTarget && (
                              <span className="tag tag-selected" data-testid="lit-target-badge">
                                命中段落
                              </span>
                            )}
                          </div>
                          <p className="lit-para-text prose-measure wrap-anywhere">
                            {isTarget
                              ? renderHighlightedParagraph(
                                  blk.text,
                                  blk.highlight_quote ??
                                    detail.highlight_quote ??
                                    (request.quoteKind === 'source_summary'
                                      ? undefined
                                      : request.quote),
                                )
                              : blk.text}
                          </p>
                        </div>
                      </React.Fragment>
                    );
                  })}
                </div>

                {displayedBlocks.windowed && displayedBlocks.hiddenAfter > 0 && (
                  <p className="meta-text">
                    后略 {displayedBlocks.hiddenAfter} 段
                  </p>
                )}
              </>
            )}
          </div>
        )}

        {detail && activeTab === 'pdf' && detail.has_pdf && pdfPreviewUrl && (
          <div className="lit-pdf-pane" data-testid="lit-pdf-pane">
            <iframe
              key={pdfPreviewUrl}
              data-testid="lit-pdf-iframe"
              className="lit-pdf-iframe"
              title={`${detail.title} 原版 PDF 预览`}
              src={pdfPreviewUrl}
            />
          </div>
        )}
      </div>
    </div>
  );
};
