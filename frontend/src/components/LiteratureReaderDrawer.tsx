import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiClient, getLiteraturePdfUrl } from '../api/client';
import { ChromeIconButton, CloseModalIcon } from './common/ChromeIconButtons';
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

const PAGE_STEP_BLOCKS = 60;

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

function renderHighlightedParagraph(
  text: string,
  highlightQuote?: string | null,
): React.ReactNode {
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

function mergeSortedBlocks(
  existing: LiteratureBlock[],
  incoming: LiteratureBlock[],
): LiteratureBlock[] {
  const map = new Map<number, LiteratureBlock>();
  for (const b of existing) {
    map.set(b.block_index, b);
  }
  for (const b of incoming) {
    const prev = map.get(b.block_index);
    map.set(b.block_index, prev?.is_target ? { ...b, is_target: true, highlight_quote: prev.highlight_quote ?? b.highlight_quote } : b);
  }
  return Array.from(map.values()).sort((a, b) => a.block_index - b.block_index);
}

export const LiteratureReaderDrawer: React.FC<LiteratureReaderDrawerProps> = ({
  request,
  domainDisplayName,
  onClose,
}) => {
  const [loading, setLoading] = useState(false);
  const [pagingDir, setPagingDir] = useState<'prev' | 'next' | 'jump' | null>(null);
  const [detail, setDetail] = useState<LiteratureDetailResponse | null>(null);
  const [blocks, setBlocks] = useState<LiteratureBlock[]>([]);
  const [windowRange, setWindowRange] = useState<{ start: number; end: number }>({
    start: 0,
    end: 0,
  });
  const [unalignedInfo, setUnalignedInfo] = useState<UnalignedFallbackDetail | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'text' | 'pdf'>('text');
  const [selectedSectionIdx, setSelectedSectionIdx] = useState<string>('window');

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
      setBlocks([]);
      setWindowRange({ start: 0, end: 0 });
      setUnalignedInfo(null);
      setErrorMsg(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setDetail(null);
    setBlocks([]);
    setUnalignedInfo(null);
    setErrorMsg(null);
    setSelectedSectionIdx('window');
    setActiveTab(request.initialTab === 'pdf' ? 'pdf' : 'text');

    const queryQuote =
      request.quoteKind === 'source_summary' ? undefined : request.quote;

    apiClient
      .getLiteratureDetail(request.domainId, request.sourceId, {
        location: request.location,
        quote: queryQuote,
        quoteKind: request.quoteKind,
        sessionId: request.sessionId,
        window: 40,
      })
      .then((res) => {
        if (cancelled) return;
        setDetail(res);
        setBlocks(res.blocks ?? []);
        const start =
          typeof res.window_start === 'number'
            ? res.window_start
            : (res.blocks?.[0]?.block_index ?? 0);
        const end =
          typeof res.window_end === 'number'
            ? res.window_end
            : (res.blocks?.length
                ? res.blocks[res.blocks.length - 1].block_index + 1
                : 0);
        setWindowRange({ start, end });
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
              ? (err.detail as { detail: Record<string, unknown> }).detail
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

  useEffect(() => {
    if (activeTab !== 'text' || !detail || detail.target_block_index == null) return;
    const timer = window.setTimeout(() => {
      targetBlockRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [activeTab, detail]);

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

  if (!request) return null;

  const hasPrev = windowRange.start > 0;
  const hasNext = Boolean(detail && windowRange.end < detail.total_blocks);

  const handleLoadMore = async (dir: 'prev' | 'next') => {
    if (!detail || pagingDir) return;
    const nextOffset =
      dir === 'prev'
        ? Math.max(0, windowRange.start - PAGE_STEP_BLOCKS)
        : windowRange.end;
    const nextLimit =
      dir === 'prev'
        ? windowRange.start - nextOffset
        : Math.min(PAGE_STEP_BLOCKS, detail.total_blocks - windowRange.end);
    if (nextLimit <= 0) return;

    setPagingDir(dir);
    try {
      const res = await apiClient.getLiteratureDetail(request.domainId, detail.source_id, {
        offset: nextOffset,
        limit: nextLimit,
        sessionId: request.sessionId,
      });
      setBlocks((prev) => mergeSortedBlocks(prev, res.blocks ?? []));
      setWindowRange((prev) => ({
        start: Math.min(prev.start, res.window_start ?? nextOffset),
        end: Math.max(prev.end, res.window_end ?? nextOffset + nextLimit),
      }));
    } catch {
      // Keep current blocks on pagination error
    } finally {
      setPagingDir(null);
    }
  };

  const handleSelectSection = async (nextVal: string) => {
    setSelectedSectionIdx(nextVal);
    if (!detail || nextVal === 'window') return;
    const sec = detail.toc[Number(nextVal)];
    if (!sec) return;
    setPagingDir('jump');
    try {
      const res = await apiClient.getLiteratureDetail(request.domainId, detail.source_id, {
        centerBlock: sec.start_block,
        window: 40,
        sessionId: request.sessionId,
      });
      setBlocks(res.blocks ?? []);
      setWindowRange({
        start: res.window_start ?? sec.start_block,
        end: res.window_end ?? sec.end_block + 1,
      });
      scrollContainerRef.current?.scrollTo({ top: 0, behavior: 'smooth' });
    } catch {
      // Ignore jump error
    } finally {
      setPagingDir(null);
    }
  };

  const handleJumpToTarget = async () => {
    if (!detail || detail.target_block_index == null) return;
    setSelectedSectionIdx('window');
    const inLoaded = blocks.some((b) => b.block_index === detail.target_block_index);
    if (!inLoaded) {
      setPagingDir('jump');
      try {
        const queryQuote =
          request.quoteKind === 'source_summary' ? undefined : request.quote;
        const res = await apiClient.getLiteratureDetail(request.domainId, detail.source_id, {
          location: request.location,
          quote: queryQuote,
          quoteKind: request.quoteKind,
          window: 40,
          sessionId: request.sessionId,
        });
        setBlocks(res.blocks ?? []);
        setWindowRange({
          start: res.window_start ?? 0,
          end: res.window_end ?? (res.blocks?.length ?? 0),
        });
      } finally {
        setPagingDir(null);
      }
    }
    window.setTimeout(() => {
      targetBlockRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 40);
  };

  const titleText =
    detail?.title ||
    unalignedInfo?.title ||
    request.fallbackTitle ||
    request.sourceId;
  const doiText = detail?.doi ?? unalignedInfo?.doi ?? request.fallbackDoi ?? null;
  const locationDisplay = detail?.matched_location || request.location || null;
  const physicalPageLabel = effectivePdfPage ? `物理第 ${effectivePdfPage} 页` : null;
  const normLocToken = (val: string): string => val.replace(/[\s()（）]+/g, '');
  const isDuplicatePhysicalPage = Boolean(
    locationDisplay &&
      physicalPageLabel &&
      normLocToken(locationDisplay) === normLocToken(physicalPageLabel),
  );
  const pdfUnavailableMessage =
    detail && !detail.has_pdf
      ? resolvePdfUnavailableMessage({
          reason: detail.pdf_unavailable_reason,
          sourceFormat: detail.source_format,
        })
      : null;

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
        <div className="lit-drawer-header">
          <div className="drawer-head-nowrap">
            <div className="stack-sm drawer-head-main">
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
            <ChromeIconButton
              data-testid="btn-close-lit-drawer"
              label="关闭原文"
              title="关闭文献原文抽屉"
              icon={<CloseModalIcon size={16} />}
              onClick={onClose}
            />
          </div>

          {locationDisplay && (
            <div className="lit-location-bar" data-testid="lit-drawer-location">
              <div className="row-wrap" style={{ minWidth: 0 }}>
                <span className="meta-text wrap-anywhere">
                  引用定位：
                  <strong style={{ color: 'var(--text-primary)' }}>
                    {isDuplicatePhysicalPage && physicalPageLabel ? physicalPageLabel : locationDisplay}
                  </strong>
                  {!isDuplicatePhysicalPage && physicalPageLabel ? `（${physicalPageLabel}）` : ''}
                </span>
                {detail?.page_summary_only && (
                  <span
                    className="tag tag-warning"
                    data-testid="lit-page-summary-notice"
                  >
                    页级摘要引用，无逐字命中段落
                  </span>
                )}
              </div>
              {activeTab === 'text' && detail?.target_block_index != null && !detail?.page_summary_only && (
                <button
                  type="button"
                  data-testid="btn-lit-jump-target"
                  onClick={() => void handleJumpToTarget()}
                >
                  跳至命中段落
                </button>
              )}
            </div>
          )}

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
                来源摘要：{request.quote}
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
            {!detail.has_parsed_text || blocks.length === 0 ? (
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
                      disabled={pagingDir !== null}
                      onChange={(e) => void handleSelectSection(e.target.value)}
                      style={{ flex: '1 1 240px', maxWidth: '100%' }}
                    >
                      <option value="window">
                        当前段落窗口 #{windowRange.start + 1}–#{windowRange.end}（共{' '}
                        {detail.total_blocks} 段）
                      </option>
                      {detail.toc.map((sec, sIdx) => (
                        <option key={`${sec.section_title}-${sIdx}`} value={String(sIdx)}>
                          {sec.section_title} ({sec.para_range})
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {hasPrev && (
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <span className="meta-text">前略 {windowRange.start} 段</span>
                    <button
                      type="button"
                      data-testid="btn-lit-load-prev"
                      disabled={pagingDir !== null}
                      onClick={() => void handleLoadMore('prev')}
                    >
                      {pagingDir === 'prev' ? '加载中…' : '向上加载前段'}
                    </button>
                  </div>
                )}

                <div className="lit-blocks-list" data-testid="lit-blocks-list">
                  {blocks.map((blk, idx) => {
                    const prevSec = idx > 0 ? blocks[idx - 1].section_title : null;
                    const showSectionHeading = blk.section_title !== prevSec;
                    const isTarget =
                      !detail.page_summary_only &&
                      (blk.is_target === true ||
                        (detail.target_block_index != null &&
                          blk.block_index === detail.target_block_index));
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
                              <span
                                className="tag tag-selected"
                                data-testid="lit-target-badge"
                              >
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

                {hasNext && (
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <span className="meta-text">
                      后略 {Math.max(0, detail.total_blocks - windowRange.end)} 段
                    </span>
                    <button
                      type="button"
                      data-testid="btn-lit-load-next"
                      disabled={pagingDir !== null}
                      onClick={() => void handleLoadMore('next')}
                    >
                      {pagingDir === 'next' ? '加载中…' : '向下加载更多段落'}
                    </button>
                  </div>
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
