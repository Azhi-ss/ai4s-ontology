import type { LiteratureBlock } from '../types/ontology';

export interface ReaderCellItem {
  block_index: number;
  para_label: string;
  lines: string[];
  text: string;
  is_target: boolean;
  highlight_quote?: string | null;
}

export interface ReaderProseSegment {
  block_index: number;
  para_label: string;
  text: string;
  is_target: boolean;
  highlight_quote?: string | null;
}

export type ReaderDisplayGroup =
  | {
      kind: 'page_divider';
      id: string;
      label: string;
      page_badge: string | null;
      pdf_page?: number | null;
    }
  | {
      kind: 'running_note';
      id: string;
      text: string;
      block_indices: number[];
      para_range: string;
      is_target: false;
    }
  | {
      kind: 'markdown_table';
      id: string;
      caption: string;
      headers: string[];
      rows: string[][];
      block_indices: number[];
      para_range: string;
      is_target: boolean;
      highlight_quote?: string | null;
    }
  | {
      kind: 'table_card';
      id: string;
      caption: string;
      layout: 'table' | 'rows' | 'grid';
      headers?: string[];
      rows?: string[][];
      column_blocks?: ReaderCellItem[];
      row_blocks?: ReaderCellItem[];
      cells: ReaderCellItem[];
      extra_cells?: ReaderCellItem[];
      block_indices: number[];
      para_range: string;
      is_target: boolean;
      target_block_index?: number | null;
    }
  | {
      kind: 'prose';
      id: string;
      block_indices: number[];
      para_range: string;
      is_target: boolean;
      target_block_index?: number | null;
      segments: ReaderProseSegment[];
    };

const TABLE_CAPTION_RE = /^(?:表\s*\d+(?:[.\-－—]\d+)*|Table\s+\d+(?:[.\-]\d+)*)\b/i;
const FIGURE_CAPTION_RE = /^(?:图\s*\d+(?:[.\-－—]\d+)*|Fig(?:ure)?\.?\s*\d+(?:[.\-]\d+)*)\b/i;
const HEADING_START_RE =
  /^(?:\d{1,2}(?:\.\d{1,2}){1,3}\s*[\u4e00-\u9fffA-Za-z]|第[一二三四五六七八九十\d]+[章节篇条]\s*\S|[（(]\d+[）)]\s*\S|[①②③④⑤⑥⑦⑧⑨⑩]\s*\S)/;
const SENTENCE_END_RE = /[。！？；.!?:：”’」》）)\]]\s*$/;
const PURE_NUMBER_RE = /^\s*[-—–]?\s*\d{1,4}\s*[-—–]?\s*$/;
const PURE_PAGE_SEC_RE = /^(?:物理\s*第?\s*\d+\s*页|第\s*\d+\s*页|Page\s*\d+)$/i;
const CJK_CHAR_RE = /[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]/;
const TRAILING_TABLE_CAP_RE =
  /\n((?:表\s*\d+(?:[.\-－—]\d+)*|Table\s+\d+(?:[.\-]\d+)*)[^\n]{0,40})\s*$/i;

export function unwrapPdfSoftLineBreaks(text: string): string {
  const raw = (text || '').replace(/\r\n/g, '\n').trim();
  if (!raw || !raw.includes('\n')) return raw;
  const lines = raw
    .split('\n')
    .map((ln) => ln.trim())
    .filter(Boolean);
  if (lines.length <= 1) return lines[0] ?? '';

  const parts: string[] = [lines[0]];
  for (let i = 1; i < lines.length; i += 1) {
    const nxt = lines[i];
    const prev = parts[parts.length - 1];
    const startsNewPara =
      HEADING_START_RE.test(nxt) ||
      TABLE_CAPTION_RE.test(nxt) ||
      FIGURE_CAPTION_RE.test(nxt) ||
      nxt.startsWith('•') ||
      nxt.startsWith('·') ||
      nxt.startsWith('- ') ||
      nxt.startsWith('* ');
    const prevIsHeading = prev.length <= 36 && HEADING_START_RE.test(prev);
    const prevEndedSentence = /[。！？；.!?]\s*$/.test(prev);
    if (startsNewPara || prevIsHeading || (prevEndedSentence && prev.length >= 34)) {
      parts.push(`\n${nxt}`);
    } else {
      const prevLast = prev[prev.length - 1] ?? '';
      const nxtFirst = nxt[0] ?? '';
      if (CJK_CHAR_RE.test(prevLast) || CJK_CHAR_RE.test(nxtFirst)) {
        parts.push(nxt);
      } else if (prevLast === '-') {
        parts[parts.length - 1] = prev.slice(0, -1);
        parts.push(nxt);
      } else {
        parts.push(` ${nxt}`);
      }
    }
  }
  return parts.join('');
}

function isMarkdownPipeTable(text: string): boolean {
  const lines = (text || '')
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  const pipeLines = lines.filter((l) => (l.match(/\|/g) ?? []).length >= 2);
  return pipeLines.length >= 2;
}

function parseMarkdownPipeTable(
  text: string,
): { headers: string[]; rows: string[][] } | null {
  const lines = (text || '')
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  const rows: string[][] = [];
  for (const ln of lines) {
    if ((ln.match(/\|/g) ?? []).length < 2) continue;
    const inner = ln.replace(/^\|+|\|+$/g, '');
    const cells = inner.split('|').map((c) => c.trim());
    if (cells.every((c) => !c || /^:?-{2,}:?$/.test(c))) continue;
    if (cells.some(Boolean)) rows.push(cells);
  }
  if (rows.length < 2) return null;
  const colCount = Math.max(...rows.map((r) => r.length));
  const norm = rows.map((r) => [...r, ...Array(Math.max(0, colCount - r.length)).fill('')]);
  return { headers: norm[0], rows: norm.slice(1) };
}

function collectRepeatedRunningHeaders(blocks: LiteratureBlock[]): Set<string> {
  const pagesByText = new Map<string, Set<number>>();
  for (const b of blocks) {
    if (b.pdf_page == null) continue;
    if (b.para_no != null && b.para_no > 2) continue;
    const clean = (b.text || '').replace(/\s+/g, ' ').trim();
    if (!clean || clean.length > 64 || clean.includes('。')) continue;
    const set = pagesByText.get(clean) ?? new Set<number>();
    set.add(b.pdf_page);
    pagesByText.set(clean, set);
  }
  const out = new Set<string>();
  for (const [txt, pgs] of pagesByText.entries()) {
    if (pgs.size >= 2) out.add(txt);
  }
  return out;
}

function isRunningHeaderOrFooter(
  text: string,
  docTitle: string,
  isTarget: boolean,
  repeatedHeaders?: Set<string>,
): boolean {
  if (isTarget) return false;
  const clean = (text || '').replace(/\s+/g, ' ').trim();
  if (!clean) return true;
  if (PURE_NUMBER_RE.test(clean)) return true;
  if (repeatedHeaders && repeatedHeaders.has(clean)) return true;
  const normT = (docTitle || '').replace(/[\s《》\-—·]+/g, '');
  const normC = clean.replace(/[\s《》\-—·]+/g, '');
  if (normT.length >= 8 && normC.length >= 8) {
    if (
      normC === normT ||
      (normC.length <= normT.length + 14 &&
        normC.includes(normT.slice(0, 10)) &&
        !clean.includes('。'))
    ) {
      return true;
    }
  }
  return false;
}

function isTableCaption(text: string): boolean {
  const clean = (text || '').replace(/\s+/g, ' ').trim();
  return Boolean(clean && clean.length <= 64 && TABLE_CAPTION_RE.test(clean));
}

function isShortTableSubtitle(text: string): boolean {
  const clean = (text || '').replace(/\s+/g, ' ').trim();
  if (!clean || clean.length > 40) return false;
  if (/[。！？.!?]/.test(clean)) return false;
  return !HEADING_START_RE.test(clean);
}

function isFragmentCellBlock(text: string): boolean {
  const raw = (text || '').trim();
  if (!raw || raw.length > 120) return false;
  const lines = raw
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length === 0) return false;
  const first = lines[0];
  if (HEADING_START_RE.test(first) || FIGURE_CAPTION_RE.test(first)) return false;
  if (/[。！？!?]/.test(raw)) return false;
  if (lines.length >= 2) {
    const avgLen = lines.reduce((acc, ln) => acc + ln.length, 0) / lines.length;
    const maxLen = Math.max(...lines.map((ln) => ln.length));
    return avgLen <= 18 && maxLen <= 34;
  }
  return first.length <= 34;
}

function formatParaRange(blocks: LiteratureBlock[]): string {
  if (blocks.length === 0) return '';
  const firstLbl = (blocks[0].para_label || '').trim();
  const lastLbl = (blocks[blocks.length - 1].para_label || '').trim();
  if (blocks.length === 1 || firstLbl === lastLbl) return firstLbl;
  const pFirst = blocks[0].para_no;
  const pLast = blocks[blocks.length - 1].para_no;
  if (typeof pFirst === 'number' && typeof pLast === 'number') {
    return `¶${pFirst}–${pLast}`;
  }
  return `${firstLbl}–${lastLbl}`;
}

const COLUMN_HEADER_HINTS = new Set([
  '名称',
  '单位',
  '消耗量',
  '来源',
  '用途',
  '储存方式',
  '项目',
  '指标',
]);

function buildStructuredTableOrGrid(
  cellBlocks: Array<LiteratureBlock & { _isTarget: boolean }>,
): {
  layout: 'table' | 'rows' | 'grid';
  headers?: string[];
  rows?: string[][];
  column_blocks?: ReaderCellItem[];
  row_blocks?: ReaderCellItem[];
  cells: ReaderCellItem[];
  extra_cells?: ReaderCellItem[];
} {
  const parsedCells: ReaderCellItem[] = cellBlocks.map((b) => {
    let rawLines = (b.text || '')
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean);
    if (rawLines.length >= 3 && PURE_NUMBER_RE.test(rawLines[rawLines.length - 1])) {
      const prevLine = rawLines[rawLines.length - 2];
      if (/\d+\.\d+/.test(prevLine) || rawLines[rawLines.length - 1].length <= 3) {
        rawLines = rawLines.slice(0, -1);
      }
    }
    return {
      block_index: b.block_index,
      para_label: b.para_label || '',
      lines: rawLines,
      text: rawLines.join(' '),
      is_target: b._isTarget,
      highlight_quote: b.highlight_quote,
    };
  });

  const countFreq = new Map<number, number>();
  for (const c of parsedCells) {
    if (c.lines.length >= 2) {
      countFreq.set(c.lines.length, (countFreq.get(c.lines.length) ?? 0) + 1);
    }
  }
  let modeCols = 0;
  let modeFreq = 0;
  for (const [cols, freq] of countFreq.entries()) {
    if (freq > modeFreq) {
      modeCols = cols;
      modeFreq = freq;
    }
  }

  if (modeCols >= 2 && modeCols <= 6 && modeFreq >= 3) {
    const matched = parsedCells.filter((c) => c.lines.length === modeCols);
    const extra = parsedCells.filter((c) => c.lines.length !== modeCols);
    const firstLines = matched.map((c) => c.lines[0]);
    const looksColumnMajor =
      modeCols >= 3 &&
      firstLines.every((fl) => fl.length <= 6 && !/\d/.test(fl)) &&
      firstLines.some((fl) => COLUMN_HEADER_HINTS.has(fl));
    if (looksColumnMajor) {
      const headers = matched.map((c) => c.lines[0]);
      const rows = Array.from({ length: modeCols - 1 }, (_, rIdx) =>
        matched.map((c) => c.lines[rIdx + 1] ?? ''),
      );
      return {
        layout: 'table',
        headers,
        rows,
        column_blocks: matched,
        cells: parsedCells,
        extra_cells: extra,
      };
    }
    return {
      layout: 'rows',
      row_blocks: matched,
      cells: parsedCells,
      extra_cells: extra,
    };
  }

  return { layout: 'grid', cells: parsedCells };
}

function canMergeProse(prevBlk: LiteratureBlock, nextBlk: LiteratureBlock): boolean {
  if (prevBlk.section_title !== nextBlk.section_title) return false;
  if (prevBlk.pdf_page !== nextBlk.pdf_page) return false;
  const prevTxt = (prevBlk.text || '').trim();
  const nextTxt = (nextBlk.text || '').trim();
  if (!prevTxt || !nextTxt) return false;
  if (SENTENCE_END_RE.test(prevTxt)) return false;
  if (
    prevTxt.length <= 36 &&
    (HEADING_START_RE.test(prevTxt) ||
      TABLE_CAPTION_RE.test(prevTxt) ||
      FIGURE_CAPTION_RE.test(prevTxt))
  ) {
    return false;
  }
  if (
    HEADING_START_RE.test(nextTxt) ||
    TABLE_CAPTION_RE.test(nextTxt) ||
    FIGURE_CAPTION_RE.test(nextTxt)
  ) {
    return false;
  }
  if (PURE_NUMBER_RE.test(nextTxt)) return false;
  return true;
}

export function coalesceReaderBlocks(
  blocks: LiteratureBlock[],
  opts: {
    targetBlockIndex?: number | null;
    pageSummaryOnly?: boolean;
    docTitle?: string;
  } = {},
): ReaderDisplayGroup[] {
  if (!blocks || blocks.length === 0) return [];
  const docTitle = opts.docTitle ?? '';
  const prepared = blocks.map((b) => ({
    ...b,
    _isTarget:
      !opts.pageSummaryOnly &&
      (b.is_target === true ||
        (opts.targetBlockIndex != null && b.block_index === opts.targetBlockIndex)),
  }));

  const repeatedHeaders = collectRepeatedRunningHeaders(prepared);
  const groups: ReaderDisplayGroup[] = [];
  let i = 0;
  let lastDividerKey = '';
  let pendingTableCaption: string | null = null;

  const emitDividerIfNeeded = (blk: LiteratureBlock) => {
    const sec = (blk.section_title || '正文').trim();
    const page = blk.pdf_page ?? null;
    const key = `${sec}::${page ?? ''}`;
    if (key === lastDividerKey) return;
    lastDividerKey = key;
    const isPurePage = PURE_PAGE_SEC_RE.test(sec);
    const label = isPurePage && page != null ? `物理第 ${page} 页` : sec;
    const pageBadge = isPurePage ? null : page != null ? `第 ${page} 页` : null;
    groups.push({
      kind: 'page_divider',
      id: `div-${blk.block_index}`,
      label,
      page_badge: pageBadge,
      pdf_page: page,
    });
  };

  while (i < prepared.length) {
    const blk = prepared[i];
    emitDividerIfNeeded(blk);
    const sec = blk.section_title;
    const page = blk.pdf_page;
    const txt = (blk.text || '').trim();

    if (isRunningHeaderOrFooter(txt, docTitle, blk._isTarget, repeatedHeaders)) {
      groups.push({
        kind: 'running_note',
        id: `note-${blk.block_index}`,
        text: txt,
        block_indices: [blk.block_index],
        para_range: blk.para_label || '',
        is_target: false,
      });
      i += 1;
      continue;
    }

    if (isMarkdownPipeTable(txt)) {
      const parsedMd = parseMarkdownPipeTable(txt);
      if (parsedMd) {
        groups.push({
          kind: 'markdown_table',
          id: `mdtbl-${blk.block_index}`,
          caption: pendingTableCaption ?? '',
          headers: parsedMd.headers,
          rows: parsedMd.rows,
          block_indices: [blk.block_index],
          para_range: blk.para_label || '',
          is_target: blk._isTarget,
          highlight_quote: blk.highlight_quote,
        });
        pendingTableCaption = null;
        i += 1;
        continue;
      }
    }

    const startsTableCap =
      isTableCaption(txt) ||
      (pendingTableCaption !== null && isShortTableSubtitle(txt));

    if (startsTableCap || isFragmentCellBlock(txt)) {
      let j = i;
      const captionParts: string[] = [];
      if (pendingTableCaption) captionParts.push(pendingTableCaption);
      const cellBlocks: Array<LiteratureBlock & { _isTarget: boolean }> = [];
      const allBlocks: Array<LiteratureBlock & { _isTarget: boolean }> = [];

      while (
        j < prepared.length &&
        prepared[j].section_title === sec &&
        prepared[j].pdf_page === page
      ) {
        const cand = prepared[j];
        const ctxt = (cand.text || '').trim();
        if (isRunningHeaderOrFooter(ctxt, docTitle, cand._isTarget, repeatedHeaders)) break;
        if (isTableCaption(ctxt)) {
          if (cellBlocks.length >= 2) break;
          captionParts.push(ctxt.replace(/\s+/g, ' ').trim());
          allBlocks.push(cand);
          j += 1;
          continue;
        }
        if (
          captionParts.length > 0 &&
          cellBlocks.length === 0 &&
          isShortTableSubtitle(ctxt) &&
          !ctxt.includes('\n')
        ) {
          captionParts.push(ctxt.replace(/\s+/g, ' ').trim());
          allBlocks.push(cand);
          j += 1;
          continue;
        }
        if (isFragmentCellBlock(ctxt)) {
          cellBlocks.push(cand);
          allBlocks.push(cand);
          j += 1;
          continue;
        }
        break;
      }

      const hasTableCluster =
        (captionParts.length > 0 && cellBlocks.length >= 2) ||
        cellBlocks.length >= 3;
      if (hasTableCluster) {
        const structured = buildStructuredTableOrGrid(cellBlocks);
        const uniqCaps = Array.from(new Set(captionParts.filter(Boolean)));
        groups.push({
          kind: 'table_card',
          id: `tbl-${allBlocks[0].block_index}`,
          caption: uniqCaps.join(' · ') || '表格与数据片段',
          block_indices: allBlocks.map((b) => b.block_index),
          para_range: formatParaRange(allBlocks),
          is_target: allBlocks.some((b) => b._isTarget),
          target_block_index:
            allBlocks.find((b) => b._isTarget)?.block_index ?? null,
          ...structured,
        });
        pendingTableCaption = null;
        i = j;
        continue;
      }
    }

    pendingTableCaption = null;
    const proseBlocks: Array<LiteratureBlock & { _isTarget: boolean }> = [blk];
    const trailingCapM = TRAILING_TABLE_CAP_RE.exec(txt);
    let firstOverride: string | null = null;
    if (
      trailingCapM &&
      i + 1 < prepared.length &&
      prepared[i + 1].pdf_page === page
    ) {
      firstOverride = txt.slice(0, trailingCapM.index).trim();
      pendingTableCaption = trailingCapM[1].replace(/\s+/g, ' ').trim();
      i += 1;
    } else {
      let j = i + 1;
      while (j < prepared.length && canMergeProse(proseBlocks[proseBlocks.length - 1], prepared[j])) {
        if (
          isFragmentCellBlock(prepared[j].text || '') &&
          j + 2 < prepared.length &&
          isFragmentCellBlock(prepared[j + 1].text || '')
        ) {
          break;
        }
        proseBlocks.push(prepared[j]);
        j += 1;
      }
      i = j;
    }

    const segments: ReaderProseSegment[] = proseBlocks.map((sb, idx) => ({
      block_index: sb.block_index,
      para_label: sb.para_label || '',
      text: unwrapPdfSoftLineBreaks(
        idx === 0 && firstOverride !== null ? firstOverride : sb.text || '',
      ),
      is_target: sb._isTarget,
      highlight_quote: sb.highlight_quote,
    }));

    groups.push({
      kind: 'prose',
      id: `prose-${proseBlocks[0].block_index}`,
      block_indices: proseBlocks.map((b) => b.block_index),
      para_range: formatParaRange(proseBlocks),
      is_target: proseBlocks.some((b) => b._isTarget),
      target_block_index:
        proseBlocks.find((b) => b._isTarget)?.block_index ?? null,
      segments,
    });
  }

  return groups;
}
