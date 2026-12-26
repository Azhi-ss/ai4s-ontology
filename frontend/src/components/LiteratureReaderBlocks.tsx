import React from 'react';
import type { ReaderDisplayGroup } from './literatureReaderCoalescer';
import { unwrapPdfSoftLineBreaks } from './literatureReaderCoalescer';

export function renderHighlightedParagraph(
  text: string,
  highlightQuote?: string | null,
): React.ReactNode {
  const rawNeedle = (highlightQuote ?? '').trim();
  if (!rawNeedle || rawNeedle.length < 4) {
    return text;
  }
  const candidates = [rawNeedle, unwrapPdfSoftLineBreaks(rawNeedle)];
  const lowerText = text.toLowerCase();
  for (const needle of candidates) {
    if (!needle || needle.length < 4) continue;
    const idx = lowerText.indexOf(needle.toLowerCase());
    if (idx >= 0) {
      return (
        <>
          {text.slice(0, idx)}
          <mark className="lit-quote-mark" data-testid="lit-quote-highlight">
            {text.slice(idx, idx + needle.length)}
          </mark>
          {text.slice(idx + needle.length)}
        </>
      );
    }
  }
  // Whitespace-tolerant fallback when PDF line wraps differ between raw quote & unwrapped prose
  const compactNeedle = rawNeedle.replace(/\s+/g, '').toLowerCase();
  if (compactNeedle.length >= 6) {
    const mapIdx: number[] = [];
    let compactText = '';
    for (let i = 0; i < text.length; i += 1) {
      if (!/\s/.test(text[i])) {
        mapIdx.push(i);
        compactText += text[i].toLowerCase();
      }
    }
    const pos = compactText.indexOf(compactNeedle);
    if (pos >= 0) {
      const start = mapIdx[pos];
      const end = mapIdx[pos + compactNeedle.length - 1] + 1;
      return (
        <>
          {text.slice(0, start)}
          <mark className="lit-quote-mark" data-testid="lit-quote-highlight">
            {text.slice(start, end)}
          </mark>
          {text.slice(end)}
        </>
      );
    }
  }
  return text;
}

interface LiteratureReaderBlocksProps {
  displayGroups: ReaderDisplayGroup[];
  fallbackQuote?: string | null;
  targetBlockRef: React.MutableRefObject<HTMLElement | null>;
}

export const LiteratureReaderBlocks: React.FC<LiteratureReaderBlocksProps> = ({
  displayGroups,
  fallbackQuote,
  targetBlockRef,
}) => {
  const assignTargetRef = (el: HTMLElement | null) => {
    if (el) {
      targetBlockRef.current = el;
    }
  };

  return (
  <div className="lit-blocks-list" data-testid="lit-blocks-list">
    {displayGroups.map((grp) => {
      if (grp.kind === 'page_divider') {
        return (
          <div
            key={grp.id}
            className="lit-page-divider"
            data-testid="lit-page-divider"
          >
            <span className="lit-page-divider-title wrap-anywhere">
              {grp.label}
            </span>
            {grp.page_badge && (
              <span className="lit-page-divider-badge">{grp.page_badge}</span>
            )}
          </div>
        );
      }

      if (grp.kind === 'running_note') {
        return (
          <div
            key={grp.id}
            className="lit-running-note"
            data-block-index={grp.block_indices[0]}
            aria-hidden="true"
          />
        );
      }

      if (grp.kind === 'markdown_table') {
        return (
          <div
            key={grp.id}
            ref={grp.is_target ? assignTargetRef : undefined}
            className={`lit-table-card ${grp.is_target ? 'is-highlighted' : ''}`}
            data-block-index={grp.block_indices[0]}
            data-contained-blocks={grp.block_indices.join(',')}
            data-testid={grp.is_target ? 'lit-block-highlighted' : 'lit-block-item'}
          >
            <div className="lit-table-card-head">
              <span className="lit-table-card-caption wrap-anywhere">
                {grp.caption || '数据表格'}
              </span>
              <span className="lit-para-badge-group">
                {grp.is_target && (
                  <span className="tag tag-selected" data-testid="lit-target-badge">
                    命中段落
                  </span>
                )}
                <span className="lit-para-badge">{grp.para_range}</span>
              </span>
            </div>
            <div className="lit-table-scroll">
              <table className="lit-structured-table">
                <thead>
                  <tr>
                    {grp.headers.map((h, hIdx) => (
                      <th key={hIdx}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {grp.rows.map((row, rIdx) => (
                    <tr key={rIdx}>
                      {row.map((cell, cIdx) => (
                        <td key={cIdx}>
                          {grp.is_target
                            ? renderHighlightedParagraph(
                                cell,
                                grp.highlight_quote ?? fallbackQuote,
                              )
                            : cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        );
      }

      if (grp.kind === 'table_card') {
        const colBlocks = grp.column_blocks ?? [];
        const hasInnerTarget =
          (grp.layout === 'table' &&
            (colBlocks.some((c) => c.is_target) ||
              (grp.extra_cells?.some((c) => c.is_target) ?? false))) ||
          (grp.layout === 'rows' &&
            ((grp.row_blocks?.some((r) => r.is_target) ?? false) ||
              (grp.extra_cells?.some((c) => c.is_target) ?? false))) ||
          (grp.layout === 'grid' && grp.cells.some((c) => c.is_target));

        return (
          <div
            key={grp.id}
            ref={grp.is_target && !hasInnerTarget ? assignTargetRef : undefined}
            className={`lit-table-card ${grp.is_target ? 'is-highlighted' : ''}`}
            data-block-index={grp.target_block_index ?? grp.block_indices[0]}
            data-contained-blocks={grp.block_indices.join(',')}
            data-testid={grp.is_target ? 'lit-block-highlighted' : 'lit-block-item'}
          >
            <div className="lit-table-card-head">
              <span className="lit-table-card-caption wrap-anywhere">
                {grp.is_target && !hasInnerTarget
                  ? renderHighlightedParagraph(grp.caption, fallbackQuote)
                  : grp.caption}
              </span>
              <span className="lit-para-badge-group">
                {grp.is_target && (
                  <span className="tag tag-selected" data-testid="lit-target-badge">
                    命中段落
                  </span>
                )}
                <span className="lit-para-badge">{grp.para_range}</span>
              </span>
            </div>

            {grp.layout === 'table' && grp.headers && grp.rows ? (
              <>
                <div className="lit-table-scroll">
                  <table className="lit-structured-table">
                    <thead>
                      <tr>
                        {grp.headers.map((h, hIdx) => {
                          const colBlk = colBlocks[hIdx];
                          const isColTarget = Boolean(colBlk?.is_target);
                          return (
                            <th
                              key={colBlk?.block_index ?? hIdx}
                              ref={isColTarget ? assignTargetRef : undefined}
                              className={isColTarget ? 'is-highlighted' : undefined}
                              data-block-index={colBlk?.block_index}
                              data-para-label={colBlk?.para_label}
                              title={colBlk?.para_label || undefined}
                            >
                              {isColTarget
                                ? renderHighlightedParagraph(
                                    h,
                                    colBlk?.highlight_quote ?? fallbackQuote,
                                  )
                                : h}
                            </th>
                          );
                        })}
                      </tr>
                    </thead>
                    <tbody>
                      {grp.rows.map((row, rIdx) => (
                        <tr key={rIdx}>
                          {row.map((val, cIdx) => {
                            const colBlk = colBlocks[cIdx];
                            const isColTarget = Boolean(colBlk?.is_target);
                            return (
                              <td
                                key={cIdx}
                                className={isColTarget ? 'is-highlighted' : undefined}
                                data-block-index={colBlk?.block_index}
                                data-para-label={colBlk?.para_label}
                              >
                                {isColTarget
                                  ? renderHighlightedParagraph(
                                      val,
                                      colBlk?.highlight_quote ?? fallbackQuote,
                                    )
                                  : val}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {grp.extra_cells && grp.extra_cells.length > 0 && (
                  <div className="lit-cell-grid">
                    {grp.extra_cells.map((cell) => (
                      <div
                        key={cell.block_index}
                        ref={cell.is_target ? assignTargetRef : undefined}
                        className={`lit-cell-tile ${cell.is_target ? 'is-highlighted' : ''}`}
                        data-block-index={cell.block_index}
                      >
                        <span className="lit-cell-tile-text wrap-anywhere">
                          {cell.is_target
                            ? renderHighlightedParagraph(
                                cell.text,
                                cell.highlight_quote ?? fallbackQuote,
                              )
                            : cell.text}
                        </span>
                        <span className="lit-para-badge">{cell.para_label}</span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : grp.layout === 'rows' && grp.row_blocks ? (
              <>
                {grp.extra_cells && grp.extra_cells.length > 0 && (
                  <div className="lit-cell-subnotes">
                    {grp.extra_cells.map((cell) => (
                      <span
                        key={cell.block_index}
                        ref={cell.is_target ? assignTargetRef : undefined}
                        className={`lit-cell-subnote-chip ${cell.is_target ? 'is-highlighted' : ''}`}
                        data-block-index={cell.block_index}
                      >
                        {cell.is_target
                          ? renderHighlightedParagraph(
                              cell.text,
                              cell.highlight_quote ?? fallbackQuote,
                            )
                          : cell.text}
                      </span>
                    ))}
                  </div>
                )}
                <div className="lit-table-scroll">
                  <table className="lit-structured-table">
                    <tbody>
                      {grp.row_blocks.map((rb) => (
                        <tr
                          key={rb.block_index}
                          ref={rb.is_target ? assignTargetRef : undefined}
                          className={rb.is_target ? 'is-highlighted' : ''}
                          data-block-index={rb.block_index}
                        >
                          {rb.lines.map((val, cIdx) => (
                            <td key={cIdx}>
                              {rb.is_target
                                ? renderHighlightedParagraph(
                                    val,
                                    rb.highlight_quote ?? fallbackQuote,
                                  )
                                : val}
                            </td>
                          ))}
                          <td className="lit-table-para-col">{rb.para_label}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <div className="lit-cell-grid">
                {grp.cells.map((cell) => (
                  <div
                    key={cell.block_index}
                    ref={cell.is_target ? assignTargetRef : undefined}
                    className={`lit-cell-tile ${cell.is_target ? 'is-highlighted' : ''}`}
                    data-block-index={cell.block_index}
                  >
                    <span className="lit-cell-tile-text wrap-anywhere">
                      {cell.is_target
                        ? renderHighlightedParagraph(
                            cell.text,
                            cell.highlight_quote ?? fallbackQuote,
                          )
                        : cell.text}
                    </span>
                    <span className="lit-para-badge">{cell.para_label}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      }

      return (
        <div
          key={grp.id}
          ref={grp.is_target ? assignTargetRef : undefined}
          className={`lit-para-block lit-coalesced-prose ${
            grp.is_target ? 'is-highlighted' : ''
          }`}
          data-block-index={grp.target_block_index ?? grp.block_indices[0]}
          data-contained-blocks={grp.block_indices.join(',')}
          data-testid={grp.is_target ? 'lit-block-highlighted' : 'lit-block-item'}
        >
          <div className="lit-prose-body-row">
            <p className="lit-para-text prose-measure wrap-anywhere">
              {grp.segments.map((seg, sIdx) => (
                <span
                  key={seg.block_index}
                  data-block-index={seg.block_index}
                  data-para-label={seg.para_label}
                  className={
                    seg.is_target && grp.segments.length > 1
                      ? 'lit-prose-seg-target'
                      : undefined
                  }
                >
                  {sIdx > 0 ? ' ' : ''}
                  {seg.is_target
                    ? renderHighlightedParagraph(
                        seg.text,
                        seg.highlight_quote ?? fallbackQuote,
                      )
                    : seg.text}
                </span>
              ))}
            </p>
            <div className="lit-para-aside">
              {grp.is_target && (
                <span className="tag tag-selected" data-testid="lit-target-badge">
                  命中段落
                </span>
              )}
              <span className="lit-para-badge">{grp.para_range}</span>
            </div>
          </div>
        </div>
      );
    })}
  </div>
  );
};
