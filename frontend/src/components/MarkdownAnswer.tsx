import React from 'react';
import type {
  AgentCitation,
  AtlasModuleId,
  QaModuleRedirectSpec,
} from '../types/ontology';
import { QaCitationPopoverBadge, QaMathFormula } from './chat/QaMathAndCitation';
import { QaModuleRedirectCard } from './chat/QaModuleRedirectCard';
import {
  isGfmSeparator,
  parseQaModuleRedirectBlock,
  splitGfmRow,
} from './chat/qaRichBlocksParser';

interface MarkdownAnswerProps {
  content: string;
  citations: AgentCitation[];
  termNameByCode: Map<string, string>;
  highlightedRef?: number | null;
  getDomainDisplayName?: (domainId: string) => string;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onOpenCitationRef?: (cite: AgentCitation) => void;
  onOpenCitationLiterature?: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
  onHighlightCitationRef?: (refNum: number) => void;
  onOpenLiterature?: (req: {
    domainId?: string;
    sourceId: string;
    location?: string;
  }) => void;
  onRedirectToQa?: (spec: QaModuleRedirectSpec) => void;
  onRedirectToBuilder?: (spec: QaModuleRedirectSpec) => void;
  onViewModuleInPanorama?: (moduleId: AtlasModuleId) => void;
}

interface CitationLocateMeta {
  domainId?: string;
  version?: string;
}

interface LiteratureChipMeta {
  domainId?: string;
  sourceId: string;
  location?: string;
}

const SAFE_URL_RE = /^(?:https?:\/\/|mailto:)/i;
const CORE_THESIS_PREFIX_RE =
  /^\s*(?:\*\*\s*(核心论断|核心结论)\s*[:：]?\s*\*\*\s*[:：]?|(核心论断|核心结论)\s*[:：])\s*(.*)$/;

const CHIP_OR_INLINE_RE = new RegExp(
  [
    '`(?<inlineCode>[^`\\n]+)`',
    '(?<!\\\\)\\$\\$(?<inlineDisplayMath>[^$\\n]+?)\\$\\$',
    '\\\\\\(\\s*(?<parenMath>[^\\n]+?)\\s*\\\\\\)',
    '(?<!\\\\)\\$(?!\\s)(?<dollarMath>[^$\\n]+?)(?<!\\s)\\$(?![0-9])',
    '\\[(?<refList>\\d{1,2}(?:\\s*(?:[,，、]|[-–—])\\s*\\d{1,2})*)\\](?!\\()',
    '\\[(?:文献|论文|原文)\\s*[:：]\\s*(?<litId>[A-Za-z0-9_.:-]+)(?:\\s*@\\s*(?<litDom>[^\\]|]+))?(?:\\s*\\|\\s*(?<litLoc>[^\\]]+))?\\]',
    '\\[(?<namedLabel>[^\\]|@]+?)\\s·\\s(?<namedCode>[A-Za-z0-9_:-]+)(?:\\s*(?<namedSuffix>(?:@|\\|)[^\\]]*))?\\]',
    '\\[(?<atCode>[A-Za-z0-9_:-]+)\\s@\\s(?<atRhs>[^\\]]+)\\]',
    '\\[(?<linkLabel>[^\\]]+)\\]\\((?<linkHref>[^)\\s]+)\\)',
    '\\*\\*(?<boldBody>[^*]+?)\\*\\*',
    '\\*(?<italicBody>[^*\\n]+?)\\*',
  ].join('|'),
  'g',
);

interface InlineRenderContext {
  citations: AgentCitation[];
  citationMetaByCode: Map<string, CitationLocateMeta>;
  literatureMetaBySourceId: Map<string, LiteratureChipMeta>;
  termNameByCode: Map<string, string>;
  highlightedRef?: number | null;
  getDomainDisplayName?: (domainId: string) => string;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onOpenCitationLiterature?: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
  onHighlightCitationRef?: (refNum: number) => void;
  onOpenLiterature?: (req: {
    domainId?: string;
    sourceId: string;
    location?: string;
  }) => void;
}

function isPlausibleMathExpr(expr: string): boolean {
  const clean = expr.trim();
  if (!clean) return false;
  if (/^\d+(?:[.,]\d+)?$/.test(clean)) return false;
  return true;
}

function renderInlineTokens(
  text: string,
  ctx: InlineRenderContext,
  keyPrefix: string,
): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const regex = new RegExp(CHIP_OR_INLINE_RE.source, 'g');
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let tokenIdx = 0;

  while ((match = regex.exec(text)) !== null) {
    const g = (match.groups ?? {}) as Record<string, string | undefined>;
    if (g.dollarMath !== undefined && !isPlausibleMathExpr(g.dollarMath)) {
      continue;
    }

    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }

    const key = `${keyPrefix}-${tokenIdx++}`;

    if (g.inlineCode !== undefined) {
      const unescapedBracket = g.inlineCode.trim().replace(/\\\|/g, '|');
      if (unescapedBracket.startsWith('[') && unescapedBracket.endsWith(']')) {
        const innerChip = renderInlineTokens(unescapedBracket, ctx, `${key}-chip`);
        if (innerChip.length === 1 && React.isValidElement(innerChip[0])) {
          nodes.push(innerChip[0]);
          lastIndex = regex.lastIndex;
          continue;
        }
      }
      nodes.push(
        <code key={key} className="md-inline-code">
          {g.inlineCode}
        </code>,
      );
    } else if (g.inlineDisplayMath !== undefined) {
      nodes.push(
        <QaMathFormula key={key} tex={g.inlineDisplayMath} displayMode={false} />,
      );
    } else if (g.parenMath !== undefined) {
      nodes.push(<QaMathFormula key={key} tex={g.parenMath} displayMode={false} />);
    } else if (g.dollarMath !== undefined) {
      nodes.push(<QaMathFormula key={key} tex={g.dollarMath} displayMode={false} />);
    } else if (g.refList !== undefined) {
      const nums: number[] = [];
      for (const seg of g.refList.split(/[,，、]/)) {
        const trimmed = seg.trim();
        const rm = /^(\d{1,2})\s*[-–—]\s*(\d{1,2})$/.exec(trimmed);
        if (rm) {
          const lo = Number(rm[1]);
          const hi = Number(rm[2]);
          if (lo >= 1 && hi >= lo && hi - lo <= 8 && hi <= 99) {
            for (let k = lo; k <= hi; k += 1) nums.push(k);
          }
        } else {
          const n = Number(trimmed);
          if (Number.isInteger(n) && n >= 1 && n <= 99) nums.push(n);
        }
      }
      if (nums.length > 0) {
        nums.forEach((n, ni) => {
          nodes.push(
            <QaCitationPopoverBadge
              key={`${key}-r${ni}`}
              refNum={n}
              citations={ctx.citations}
              isHighlighted={ctx.highlightedRef === n}
              getDomainDisplayName={ctx.getDomainDisplayName}
              onHighlightRef={ctx.onHighlightCitationRef}
              onOpenLiterature={ctx.onOpenCitationLiterature}
            />,
          );
        });
      } else {
        nodes.push(match[0]);
      }
    } else if (g.litId !== undefined) {
      const srcId = g.litId.trim();
      const domHint = g.litDom?.trim() || undefined;
      const locHint = g.litLoc?.trim() || undefined;
      const litMeta = ctx.literatureMetaBySourceId.get(srcId);
      if (ctx.onOpenLiterature) {
        nodes.push(
          <button
            key={key}
            type="button"
            className="concept-chip"
            data-testid={`agent-literature-chip-${srcId}`}
            onClick={() =>
              ctx.onOpenLiterature?.({
                domainId: domHint || litMeta?.domainId,
                sourceId: litMeta?.sourceId || srcId,
                location: locHint || litMeta?.location,
              })
            }
          >
            <span>文献</span>
            <span>{srcId}</span>
            {locHint ? <span>· {locHint}</span> : null}
          </button>,
        );
      } else {
        nodes.push(match[0]);
      }
    } else if (g.namedLabel !== undefined && g.namedCode !== undefined) {
      const label = g.namedLabel.trim();
      const code = g.namedCode.trim();
      const rawSuffix = g.namedSuffix?.trim() || '';
      const parsedVer = rawSuffix.startsWith('@')
        ? rawSuffix.slice(1).split('|')[0]?.trim() || undefined
        : undefined;
      const known =
        ctx.termNameByCode.has(code) ||
        ctx.citationMetaByCode.has(code) ||
        (Boolean(parsedVer) && /^[A-Za-z][A-Za-z0-9_:-]{1,}$/.test(code));
      if (known) {
        const meta = ctx.citationMetaByCode.get(code);
        nodes.push(
          <button
            key={key}
            type="button"
            className="concept-chip"
            data-testid={`agent-concept-chip-${code}`}
            onClick={() =>
              ctx.onLocateInAtlas(code, meta?.domainId, meta?.version ?? parsedVer)
            }
          >
            <span>{label}</span>
            <span className="code-id">{code}</span>
            {rawSuffix ? <span className="code-id">{rawSuffix}</span> : null}
          </button>,
        );
      } else {
        nodes.push(match[0]);
      }
    } else if (g.atCode !== undefined && g.atRhs !== undefined) {
      const code = g.atCode.trim();
      const rhsParts = g.atRhs.split('|');
      const parsedVer = rhsParts[0]?.trim() || undefined;
      const rhsLoc = rhsParts[1]?.trim() || undefined;
      const litOnly =
        !ctx.termNameByCode.has(code) &&
        !ctx.citationMetaByCode.has(code) &&
        ctx.literatureMetaBySourceId.has(code);
      if (litOnly && ctx.onOpenLiterature) {
        const litMeta = ctx.literatureMetaBySourceId.get(code)!;
        nodes.push(
          <button
            key={key}
            type="button"
            className="concept-chip"
            data-testid={`agent-literature-chip-${code}`}
            onClick={() =>
              ctx.onOpenLiterature?.({
                domainId: litMeta.domainId || parsedVer,
                sourceId: litMeta.sourceId,
                location: rhsLoc || litMeta.location,
              })
            }
          >
            {match[0]}
          </button>,
        );
      } else {
        const known =
          ctx.termNameByCode.has(code) ||
          ctx.citationMetaByCode.has(code) ||
          /^[A-Za-z][A-Za-z0-9_:-]{1,}$/.test(code);
        if (known) {
          const meta = ctx.citationMetaByCode.get(code);
          nodes.push(
            <button
              key={key}
              type="button"
              className="concept-chip"
              data-testid={`agent-concept-chip-${code}`}
              onClick={() =>
                ctx.onLocateInAtlas(code, meta?.domainId, meta?.version ?? parsedVer)
              }
            >
              {match[0]}
            </button>,
          );
        } else {
          nodes.push(match[0]);
        }
      }
    } else if (g.linkLabel !== undefined && g.linkHref !== undefined) {
      const linkLabel = g.linkLabel;
      const href = g.linkHref.trim();
      if (SAFE_URL_RE.test(href)) {
        nodes.push(
          <a
            key={key}
            className="md-link"
            href={href}
            target="_blank"
            rel="noopener noreferrer"
          >
            {renderInlineTokens(linkLabel, ctx, `${key}-a`)}
          </a>,
        );
      } else {
        nodes.push(match[0]);
      }
    } else if (g.boldBody !== undefined) {
      nodes.push(
        <strong key={key}>{renderInlineTokens(g.boldBody, ctx, `${key}-b`)}</strong>,
      );
    } else if (g.italicBody !== undefined) {
      nodes.push(
        <em key={key}>{renderInlineTokens(g.italicBody, ctx, `${key}-i`)}</em>,
      );
    }

    lastIndex = regex.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }

  return nodes;
}

/**
 * Pure-React streaming-safe Markdown renderer (zero dangerouslySetInnerHTML / raw HTML execution).
 * Supports Scholarly Atlas Core Thesis blocks, KaTeX `$...$` / `$$...$$` formulas, Hover Popover `[1]` badges,
 * GFM tables, lists, safe HTTP links, and legacy session chips.
 */
export const MarkdownAnswer: React.FC<MarkdownAnswerProps> = ({
  content,
  citations,
  termNameByCode,
  highlightedRef,
  getDomainDisplayName,
  onLocateInAtlas,
  onOpenCitationRef,
  onOpenCitationLiterature,
  onHighlightCitationRef,
  onOpenLiterature,
  onRedirectToQa,
  onRedirectToBuilder,
  onViewModuleInPanorama,
}) => {
  if (!content) return null;

  const citationMetaByCode = new Map<string, CitationLocateMeta>();
  const literatureMetaBySourceId = new Map<string, LiteratureChipMeta>();

  citations.forEach((c) => {
    if (c.code) {
      citationMetaByCode.set(c.code, {
        domainId: c.domain_id,
        version: c.version,
      });
    }
    const sid = (c.canonical_source_id || c.source_id || '').trim();
    if (sid && sid !== 'S0') {
      if (!literatureMetaBySourceId.has(sid)) {
        literatureMetaBySourceId.set(sid, {
          domainId: c.domain_id,
          sourceId: sid,
          location: c.location,
        });
      }
      if (c.source_id && c.source_id !== sid && !literatureMetaBySourceId.has(c.source_id)) {
        literatureMetaBySourceId.set(c.source_id, {
          domainId: c.domain_id,
          sourceId: sid,
          location: c.location,
        });
      }
    }
  });

  const handleOpenCitationLit = (cite: AgentCitation, initialTab: 'text' | 'pdf') => {
    if (onOpenCitationLiterature) {
      onOpenCitationLiterature(cite, initialTab);
      return;
    }
    if (initialTab === 'text' && onOpenCitationRef) {
      onOpenCitationRef(cite);
      return;
    }
    const srcId = (cite.canonical_source_id || cite.source_id || '').trim();
    if (onOpenLiterature && srcId) {
      onOpenLiterature({
        domainId: cite.domain_id,
        sourceId: srcId,
        location: cite.location,
      });
    }
  };

  const inlineCtx: InlineRenderContext = {
    citations,
    citationMetaByCode,
    literatureMetaBySourceId,
    termNameByCode,
    highlightedRef,
    getDomainDisplayName,
    onLocateInAtlas,
    onOpenCitationLiterature: handleOpenCitationLit,
    onHighlightCitationRef,
    onOpenLiterature,
  };

  const lines = content.replace(/\r\n?/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let idx = 0;
  let blockKey = 0;

  const renderInline = (text: string, prefix: string) =>
    renderInlineTokens(text, inlineCtx, prefix);

  while (idx < lines.length) {
    const line = lines[idx];
    const trimmed = line.trim();

    if (!trimmed) {
      idx += 1;
      continue;
    }

    const fenceMatch = line.match(/^\s*(```|~~~)\s*([A-Za-z0-9_-]*)\s*$/);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      const lang = fenceMatch[2] || '';
      const langLower = lang.toLowerCase();
      const codeLines: string[] = [];
      let closed = false;
      idx += 1;
      while (idx < lines.length) {
        if (lines[idx].trim().startsWith(marker)) {
          closed = true;
          idx += 1;
          break;
        }
        codeLines.push(lines[idx]);
        idx += 1;
      }
      if (langLower === 'qa-module-redirect' || langLower === 'qa_module_redirect') {
        if (!closed) {
          blocks.push(
            <div
              key={`b-${blockKey++}`}
              className="qa-redirect-skeleton"
              role="status"
              aria-live="polite"
            >
              <span className="qa-skeleton-dot" aria-hidden="true" />
              <span>正在生成全景模块边界分流指引…</span>
            </div>,
          );
        } else {
          const spec = parseQaModuleRedirectBlock(codeLines.join('\n'));
          if (spec) {
            blocks.push(
              <QaModuleRedirectCard
                key={`b-${blockKey++}`}
                spec={spec}
                onRedirectToQa={onRedirectToQa}
                onRedirectToBuilder={onRedirectToBuilder}
                onViewModuleInPanorama={onViewModuleInPanorama}
              />,
            );
          }
        }
        continue;
      }
      blocks.push(
        <pre key={`b-${blockKey++}`} className="md-code-block">
          <code data-lang={lang || undefined}>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    // Display Math Block: `$$ ... $$` or `\[ ... \]`
    const singleLineDollarMath = trimmed.match(/^\$\$(.+)\$\$$/);
    const singleLineBracketMath = trimmed.match(/^\\\[(.+)\\\]$/);
    if (singleLineDollarMath || singleLineBracketMath) {
      const expr = (singleLineDollarMath?.[1] ?? singleLineBracketMath?.[1] ?? '').trim();
      blocks.push(<QaMathFormula key={`b-${blockKey++}`} tex={expr} displayMode />);
      idx += 1;
      continue;
    }

    if (trimmed.startsWith('$$') || trimmed.startsWith('\\[')) {
      const isBracket = trimmed.startsWith('\\[');
      const closer = isBracket ? '\\]' : '$$';
      const firstBody = trimmed.slice(2).trim();
      const mathLines: string[] = firstBody ? [firstBody] : [];
      idx += 1;
      while (idx < lines.length) {
        const curTrim = lines[idx].trim();
        if (curTrim === closer || curTrim.endsWith(closer)) {
          const beforeClose = curTrim.slice(0, curTrim.length - closer.length).trim();
          if (beforeClose) mathLines.push(beforeClose);
          idx += 1;
          break;
        }
        mathLines.push(lines[idx]);
        idx += 1;
      }
      const joinedTex = mathLines.join('\n').trim();
      if (joinedTex) {
        blocks.push(<QaMathFormula key={`b-${blockKey++}`} tex={joinedTex} displayMode />);
      }
      continue;
    }

    if (/^(?:---+|\*\*\*+|___+)\s*$/.test(trimmed)) {
      blocks.push(<hr key={`b-${blockKey++}`} className="md-hr" />);
      idx += 1;
      continue;
    }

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

    if (/^\s*>\s?/.test(line)) {
      const quoteLines: string[] = [];
      while (idx < lines.length && /^\s*>\s?/.test(lines[idx])) {
        quoteLines.push(lines[idx].replace(/^\s*>\s?/, ''));
        idx += 1;
      }
      const k = `b-${blockKey++}`;
      const firstLine = quoteLines[0] ?? '';
      const thesisMatch = firstLine.match(CORE_THESIS_PREFIX_RE);
      if (thesisMatch) {
        const label = thesisMatch[1] || thesisMatch[2] || '核心论断';
        const restFirst = thesisMatch[3] ?? '';
        const bodyLines = [restFirst, ...quoteLines.slice(1)].filter((l) => l.trim().length > 0);
        blocks.push(
          <div key={k} className="qa-core-thesis" data-testid="qa-core-thesis">
            <div className="qa-core-thesis-head">
              <span className="qa-core-thesis-label">{label}</span>
              <span className="qa-core-thesis-hint">悬停或点击角标可速览原文出处</span>
            </div>
            <div className="qa-core-thesis-body">
              {bodyLines.map((ql, qi) => (
                <p key={qi} className="md-p">
                  {renderInline(ql, `${k}-th-${qi}`)}
                </p>
              ))}
            </div>
          </div>,
        );
      } else {
        blocks.push(
          <blockquote key={k} className="evidence-quote md-blockquote">
            {quoteLines.map((ql, qi) => (
              <p key={qi} className="md-p">
                {renderInline(ql, `${k}-q-${qi}`)}
              </p>
            ))}
          </blockquote>,
        );
      }
      continue;
    }

    if (
      idx + 1 < lines.length &&
      trimmed.includes('|') &&
      isGfmSeparator(lines[idx + 1])
    ) {
      const headers = splitGfmRow(line);
      idx += 2;
      const rows: string[][] = [];
      while (idx < lines.length && lines[idx].trim().includes('|') && lines[idx].trim() !== '') {
        rows.push(splitGfmRow(lines[idx]));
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
        } else if (
          items.length > 0 &&
          /^\s{2,}\S/.test(cur) &&
          !/^\s*(?:```|~~~|#|>|\$\$)/.test(cur)
        ) {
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

    const paraLines: string[] = [];
    while (idx < lines.length) {
      const cur = lines[idx];
      const curTrim = cur.trim();
      if (
        !curTrim ||
        /^\s*(?:```|~~~|#{1,6}\s|>\s?|[-*+]\s|\d+[.)]\s|\$\$|\\\[)/.test(cur) ||
        /^(?:---+|\*\*\*+|___+)\s*$/.test(curTrim) ||
        (idx + 1 < lines.length && curTrim.includes('|') && isGfmSeparator(lines[idx + 1]))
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
