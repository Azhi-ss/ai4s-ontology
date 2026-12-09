import React from 'react';
import type { AgentCitation } from '../types/ontology';

interface MarkdownAnswerProps {
  content: string;
  citations: AgentCitation[];
  termNameByCode: Map<string, string>;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
}

interface CitationLocateMeta {
  domainId?: string;
  version?: string;
}

const SAFE_URL_RE = /^(?:https?:\/\/|mailto:)/i;
const CHIP_OR_INLINE_RE =
  /`([^`\n]+)`|\[([^\]|@]+?)\s·\s([A-Za-z0-9_:-]+)(?:\s*((?:@|\|)[^\]]*))?\]|\[([A-Za-z0-9_:-]+)\s@\s([^\]]+)\]|\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+?)\*\*|\*([^*\n]+?)\*/g;

function renderInlineTokens(
  text: string,
  citationMetaByCode: Map<string, CitationLocateMeta>,
  termNameByCode: Map<string, string>,
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void,
  keyPrefix: string,
): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const regex = new RegExp(CHIP_OR_INLINE_RE.source, 'g');
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let tokenIdx = 0;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }

    const key = `${keyPrefix}-${tokenIdx++}`;

    if (match[1] !== undefined) {
      // Inline code
      nodes.push(
        <code key={key} className="md-inline-code">
          {match[1]}
        </code>,
      );
    } else if (match[2] !== undefined && match[3] !== undefined) {
      // [名称 · code] or [名称 · code @ version | source] chip
      const label = match[2].trim();
      const code = match[3].trim();
      const rawSuffix = match[4]?.trim() || '';
      const parsedVer = rawSuffix.startsWith('@')
        ? rawSuffix.slice(1).split('|')[0]?.trim() || undefined
        : undefined;
      const known =
        termNameByCode.has(code) ||
        citationMetaByCode.has(code) ||
        (Boolean(parsedVer) && /^[A-Za-z][A-Za-z0-9_:-]{1,}$/.test(code));
      if (known) {
        const meta = citationMetaByCode.get(code);
        nodes.push(
          <button
            key={key}
            type="button"
            className="concept-chip"
            data-testid={`agent-concept-chip-${code}`}
            onClick={() => onLocateInAtlas(code, meta?.domainId, meta?.version ?? parsedVer)}
          >
            <span>{label}</span>
            <span className="code-id">{code}</span>
            {rawSuffix ? <span className="code-id">{rawSuffix}</span> : null}
          </button>,
        );
      } else {
        nodes.push(match[0]);
      }
    } else if (match[5] !== undefined && match[6] !== undefined) {
      // [code @ version | source] chip
      const code = match[5].trim();
      const parsedVer = match[6].split('|')[0]?.trim() || undefined;
      const known =
        termNameByCode.has(code) ||
        citationMetaByCode.has(code) ||
        /^[A-Za-z][A-Za-z0-9_:-]{1,}$/.test(code);
      if (known) {
        const meta = citationMetaByCode.get(code);
        nodes.push(
          <button
            key={key}
            type="button"
            className="concept-chip"
            data-testid={`agent-concept-chip-${code}`}
            onClick={() => onLocateInAtlas(code, meta?.domainId, meta?.version ?? parsedVer)}
          >
            {match[0]}
          </button>,
        );
      } else {
        nodes.push(match[0]);
      }
    } else if (match[7] !== undefined && match[8] !== undefined) {
      // Markdown link — strictly allow only http(s)/mailto to block javascript:/data:
      const linkLabel = match[7];
      const href = match[8].trim();
      if (SAFE_URL_RE.test(href)) {
        nodes.push(
          <a
            key={key}
            className="md-link"
            href={href}
            target="_blank"
            rel="noopener noreferrer"
          >
            {renderInlineTokens(
              linkLabel,
              citationMetaByCode,
              termNameByCode,
              onLocateInAtlas,
              `${key}-a`,
            )}
          </a>,
        );
      } else {
        nodes.push(match[0]);
      }
    } else if (match[9] !== undefined) {
      // Bold **...** (recursively parse inline chips/links inside bold)
      nodes.push(
        <strong key={key}>
          {renderInlineTokens(
            match[9],
            citationMetaByCode,
            termNameByCode,
            onLocateInAtlas,
            `${key}-b`,
          )}
        </strong>,
      );
    } else if (match[10] !== undefined) {
      // Italic *...*
      nodes.push(
        <em key={key}>
          {renderInlineTokens(
            match[10],
            citationMetaByCode,
            termNameByCode,
            onLocateInAtlas,
            `${key}-i`,
          )}
        </em>,
      );
    }

    lastIndex = regex.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }

  return nodes;
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function isTableSeparatorLine(line: string): boolean {
  const trimmed = line.trim();
  return /^\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?$/.test(trimmed);
}

/**
 * Pure-React streaming-safe Markdown renderer (zero dangerouslySetInnerHTML / raw HTML execution).
 * Renders headings, bold/italic, ordered/unordered lists, blockquotes, fenced/inline code,
 * safe HTTP links, GFM tables, and clickable Atlas concept chips.
 */
export const MarkdownAnswer: React.FC<MarkdownAnswerProps> = ({
  content,
  citations,
  termNameByCode,
  onLocateInAtlas,
}) => {
  if (!content) return null;

  const citationMetaByCode = new Map<string, CitationLocateMeta>();
  for (const c of citations) {
    if (c.code) {
      citationMetaByCode.set(c.code, {
        domainId: c.domain_id,
        version: c.version,
      });
    }
  }

  const lines = content.replace(/\r\n?/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let idx = 0;
  let blockKey = 0;

  const renderInline = (text: string, prefix: string) =>
    renderInlineTokens(text, citationMetaByCode, termNameByCode, onLocateInAtlas, prefix);

  while (idx < lines.length) {
    const line = lines[idx];
    const trimmed = line.trim();

    if (!trimmed) {
      idx += 1;
      continue;
    }

    // 1. Fenced code block (tolerant of unclosed trailing fence during live SSE streaming)
    const fenceMatch = line.match(/^\s*(```|~~~)\s*([A-Za-z0-9_-]*)\s*$/);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      const lang = fenceMatch[2] || '';
      const codeLines: string[] = [];
      idx += 1;
      while (idx < lines.length) {
        if (lines[idx].trim().startsWith(marker)) {
          idx += 1;
          break;
        }
        codeLines.push(lines[idx]);
        idx += 1;
      }
      blocks.push(
        <pre key={`b-${blockKey++}`} className="md-code-block">
          <code data-lang={lang || undefined}>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    // 2. Horizontal rule
    if (/^(?:---+|\*\*\*+|___+)\s*$/.test(trimmed)) {
      blocks.push(<hr key={`b-${blockKey++}`} className="md-hr" />);
      idx += 1;
      continue;
    }

    // 3. ATX Heading (#..######)
    const headingMatch = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const body = headingMatch[2];
      const k = `b-${blockKey++}`;
      const inner = renderInline(body, k);
      if (level <= 2) {
        blocks.push(
          <h3 key={k} className="md-heading md-h2">
            {inner}
          </h3>,
        );
      } else if (level === 3) {
        blocks.push(
          <h4 key={k} className="md-heading md-h3">
            {inner}
          </h4>,
        );
      } else {
        blocks.push(
          <h5 key={k} className="md-heading md-h4">
            {inner}
          </h5>,
        );
      }
      idx += 1;
      continue;
    }

    // 4. Blockquote
    if (/^\s*>\s?/.test(line)) {
      const quoteLines: string[] = [];
      while (idx < lines.length && /^\s*>\s?/.test(lines[idx])) {
        quoteLines.push(lines[idx].replace(/^\s*>\s?/, ''));
        idx += 1;
      }
      const k = `b-${blockKey++}`;
      blocks.push(
        <blockquote key={k} className="evidence-quote md-blockquote">
          {quoteLines.map((ql, qi) => (
            <p key={qi} className="md-p">
              {renderInline(ql, `${k}-q-${qi}`)}
            </p>
          ))}
        </blockquote>,
      );
      continue;
    }

    // 5. GFM Table
    if (
      idx + 1 < lines.length &&
      trimmed.includes('|') &&
      isTableSeparatorLine(lines[idx + 1])
    ) {
      const headers = splitTableRow(line);
      idx += 2;
      const rows: string[][] = [];
      while (idx < lines.length && lines[idx].trim().includes('|') && lines[idx].trim() !== '') {
        rows.push(splitTableRow(lines[idx]));
        idx += 1;
      }
      const k = `b-${blockKey++}`;
      blocks.push(
        <div key={k} className="md-table-wrap">
          <table className="diff-table md-table">
            <thead>
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi}>{renderInline(h, `${k}-h-${hi}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((cells, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => (
                    <td key={ci}>{renderInline(cells[ci] ?? '', `${k}-r-${ri}-${ci}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // 6. Ordered / Unordered List
    const listStartMatch = line.match(/^(\s*)(?:([-*+])|(\d+[.)]))\s+(.*)$/);
    if (listStartMatch) {
      const isOrdered = Boolean(listStartMatch[3]);
      const items: string[] = [];
      while (idx < lines.length) {
        const cur = lines[idx];
        const m = cur.match(/^(\s*)(?:([-*+])|(\d+[.)]))\s+(.*)$/);
        if (m && Boolean(m[3]) === isOrdered) {
          items.push(m[4]);
          idx += 1;
        } else if (items.length > 0 && /^\s{2,}\S/.test(cur) && !/^\s*(?:```|~~~|#|>)/.test(cur)) {
          items[items.length - 1] += ` ${cur.trim()}`;
          idx += 1;
        } else {
          break;
        }
      }
      const k = `b-${blockKey++}`;
      const listChildren = items.map((itemText, li) => (
        <li key={li}>{renderInline(itemText, `${k}-li-${li}`)}</li>
      ));
      blocks.push(
        isOrdered ? (
          <ol key={k} className="md-list">
            {listChildren}
          </ol>
        ) : (
          <ul key={k} className="md-list">
            {listChildren}
          </ul>
        ),
      );
      continue;
    }

    // 7. Paragraph
    const paraLines: string[] = [];
    while (idx < lines.length) {
      const cur = lines[idx];
      const curTrim = cur.trim();
      if (
        !curTrim ||
        /^\s*(?:```|~~~|#{1,6}\s|>\s?|[-*+]\s|\d+[.)]\s)/.test(cur) ||
        /^(?:---+|\*\*\*+|___+)\s*$/.test(curTrim) ||
        (idx + 1 < lines.length && curTrim.includes('|') && isTableSeparatorLine(lines[idx + 1]))
      ) {
        break;
      }
      paraLines.push(cur);
      idx += 1;
    }
    const k = `b-${blockKey++}`;
    blocks.push(
      <p key={k} className="md-p">
        {paraLines.map((pl, pi) => (
          <React.Fragment key={pi}>
            {pi > 0 && <br />}
            {renderInline(pl, `${k}-p-${pi}`)}
          </React.Fragment>
        ))}
      </p>,
    );
  }

  return <>{blocks}</>;
};
