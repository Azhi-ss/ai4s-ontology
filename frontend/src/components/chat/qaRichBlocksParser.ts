import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type QaModuleRedirectSpec,
  type QaRedirectActionStatus,
} from '../../types/ontology';

export type ResearchCanvasTabId = 'figures' | 'charts' | 'citations';

export interface QaFlowStepItem {
  id: string;
  stage: string;
  window: string;
  title: string;
  summary: string;
  inputs: string;
  equipment: string;
  control: string;
  outputs: string;
  citeRefs: number[];
}

export interface QaFlowKpiItem {
  id: string;
  label: string;
  value: string;
  note: string;
  citeRef?: number;
}

export interface QaProcessFlowSpec {
  kind: 'qa-flow';
  id: string;
  figureNumber: number;
  title: string;
  subtitle: string;
  steps: QaFlowStepItem[];
  kpis: QaFlowKpiItem[];
}

export interface QaMermaidSpec {
  kind: 'mermaid';
  id: string;
  figureNumber: number;
  title: string;
  subtitle: string;
  code: string;
}

export type QaFlowFigure = QaProcessFlowSpec | QaMermaidSpec;

export interface QaChartSeriesItem {
  name: string;
  type: 'line' | 'bar';
  axis: 0 | 1;
  unit: string;
  data: Array<number | null>;
}

export interface QaChartFigure {
  id: string;
  figureNumber: number;
  title: string;
  subtitle: string;
  xAxis: string[];
  yLabel: string;
  y2Label: string;
  series: QaChartSeriesItem[];
  citeRefs: number[];
}

export interface QaMirroredTable {
  id: string;
  title: string;
  headers: string[];
  rows: string[][];
}

export type QaProseBlock =
  | {
      kind: 'markdown';
      key: string;
      markdown: string;
    }
  | {
      kind: 'pending_figure';
      key: string;
      figureKind: 'flow' | 'chart';
      label: string;
    }
  | {
      kind: 'pending_redirect';
      key: string;
      label: string;
    }
  | {
      kind: 'module_redirect';
      key: string;
      spec: QaModuleRedirectSpec;
    }
  | {
      kind: 'figure_anchor';
      key: string;
      figureId: string;
      figureNumber: number;
      targetTab: 'figures' | 'charts';
      badgeText: string;
      title: string;
      summary: string;
    };

export interface ParsedAssistantRichAnswer {
  proseBlocks: QaProseBlock[];
  flowFigures: QaFlowFigure[];
  charts: QaChartFigure[];
  tables: QaMirroredTable[];
}

const CAMEL_ONTOLOGY_PARENS_RE =
  /\s*[（(]\s*[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]+)+\s*[)）]/g;
const ONTOLOGY_BRACKET_CHIP_RE =
  /\[\s*([^\]|@·]+?)\s*·\s*[A-Z][A-Za-z0-9_:-]+\s*(?:[|@][^\]]*)?\]/g;
const ONTOLOGY_AT_VER_CHIP_RE =
  /\s*\[\s*[A-Za-z][A-Za-z0-9_:-]+\s*@\s*[^\]]+\]/g;
const ONTOLOGY_META_CODE_PARENS_RE =
  /\s*[（(]\s*(?:E[0-9a-f]{8,12}|TBox|ABox)\s*[)）]/gi;

/**
 * Strip accidental ontology modeling codes (e.g. `(MaterialBatch)` or `[材料批次 · MaterialBatch]`)
 * from visual labels so canvas diagrams stay 100% domain-pure.
 */
export function sanitizePureDomainLabel(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  return raw
    .replace(ONTOLOGY_BRACKET_CHIP_RE, '$1')
    .replace(ONTOLOGY_AT_VER_CHIP_RE, '')
    .replace(CAMEL_ONTOLOGY_PARENS_RE, '')
    .replace(ONTOLOGY_META_CODE_PARENS_RE, '')
    .replace(/^[●◆■]\s+/, '')
    .trim();
}

function parseCiteRefs(raw: unknown, singleFallback?: unknown): number[] {
  const out: number[] = [];
  const pushNum = (val: unknown) => {
    const n = typeof val === 'number' ? val : Number(String(val ?? '').replace(/[^\d]/g, ''));
    if (Number.isInteger(n) && n >= 1 && n <= 99 && !out.includes(n)) {
      out.push(n);
    }
  };
  if (Array.isArray(raw)) {
    raw.forEach(pushNum);
  } else if (raw !== undefined && raw !== null) {
    pushNum(raw);
  }
  if (singleFallback !== undefined && singleFallback !== null) {
    pushNum(singleFallback);
  }
  return out;
}

function tryParseRelaxedJson(rawText: string): Record<string, unknown> | null {
  const cleaned = rawText
    .trim()
    .replace(/,\s*([}\]])/g, '$1');
  if (!cleaned) return null;
  try {
    const parsed: unknown = JSON.parse(cleaned);
    if (typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
  } catch {
    // Fall through cleanly on malformed LLM JSON
  }
  return null;
}

function parseQaFlowBlock(
  rawJson: string,
  id: string,
  figureNumber: number,
): QaProcessFlowSpec | null {
  const obj = tryParseRelaxedJson(rawJson);
  if (!obj || !Array.isArray(obj.steps) || obj.steps.length === 0) return null;

  const steps: QaFlowStepItem[] = [];
  obj.steps.forEach((rawStep, idx) => {
    if (typeof rawStep !== 'object' || rawStep === null) return;
    const st = rawStep as Record<string, unknown>;
    const title = sanitizePureDomainLabel(st.title ?? st.name ?? `工序 ${idx + 1}`);
    if (!title) return;
    steps.push({
      id: `${id}-step-${idx}`,
      stage: sanitizePureDomainLabel(st.stage ?? `工序 ${idx + 1}`) || `工序 ${idx + 1}`,
      window: sanitizePureDomainLabel(st.window ?? st.temp ?? ''),
      title,
      summary: sanitizePureDomainLabel(st.summary ?? st.subtitle ?? ''),
      inputs: sanitizePureDomainLabel(st.inputs ?? st.input ?? '—') || '—',
      equipment: sanitizePureDomainLabel(st.equipment ?? '—') || '—',
      control: sanitizePureDomainLabel(st.control ?? st.window ?? '—') || '—',
      outputs: sanitizePureDomainLabel(st.outputs ?? st.output ?? '—') || '—',
      citeRefs: parseCiteRefs(st.cite_refs, st.cite_ref),
    });
  });

  if (steps.length === 0) return null;

  const kpis: QaFlowKpiItem[] = [];
  if (Array.isArray(obj.kpis)) {
    obj.kpis.forEach((rawKpi, idx) => {
      if (typeof rawKpi !== 'object' || rawKpi === null) return;
      const kp = rawKpi as Record<string, unknown>;
      const label = sanitizePureDomainLabel(kp.label);
      const value = sanitizePureDomainLabel(kp.value ?? kp.val);
      if (!label || !value) return;
      const refs = parseCiteRefs(kp.cite_refs, kp.cite_ref);
      kpis.push({
        id: `${id}-kpi-${idx}`,
        label,
        value,
        note: sanitizePureDomainLabel(kp.note ?? ''),
        citeRef: refs[0],
      });
    });
  }

  return {
    kind: 'qa-flow',
    id,
    figureNumber,
    title: sanitizePureDomainLabel(obj.title) || '工艺链路与机理衔接总图',
    subtitle:
      sanitizePureDomainLabel(obj.subtitle) ||
      '点击任一工序节点检视输入输出、核心装备与关键工况窗口',
    steps,
    kpis,
  };
}

function parseQaChartBlock(
  rawJson: string,
  id: string,
  figureNumber: number,
): QaChartFigure | null {
  const obj = tryParseRelaxedJson(rawJson);
  if (!obj || !Array.isArray(obj.x_axis) || !Array.isArray(obj.series)) return null;

  const xAxis = obj.x_axis
    .map((x) => sanitizePureDomainLabel(String(x ?? '')))
    .filter(Boolean);
  if (xAxis.length === 0) return null;

  const series: QaChartSeriesItem[] = [];
  obj.series.forEach((rawSer, idx) => {
    if (typeof rawSer !== 'object' || rawSer === null) return;
    const s = rawSer as Record<string, unknown>;
    if (!Array.isArray(s.data)) return;
    const nums = s.data.map((pt) => {
      if (pt === null || pt === undefined || pt === '') return null;
      const n = typeof pt === 'number' ? pt : Number(pt);
      return Number.isFinite(n) ? n : null;
    });
    if (!nums.some((v) => v !== null)) return;
    series.push({
      name: sanitizePureDomainLabel(s.name) || `序列 ${idx + 1}`,
      type: s.type === 'bar' ? 'bar' : 'line',
      axis: s.axis === 1 ? 1 : 0,
      unit: sanitizePureDomainLabel(s.unit ?? ''),
      data: nums,
    });
  });

  if (series.length === 0) return null;

  return {
    id,
    figureNumber,
    title: sanitizePureDomainLabel(obj.title) || '定量指标对比图',
    subtitle: sanitizePureDomainLabel(obj.subtitle ?? ''),
    xAxis,
    yLabel: sanitizePureDomainLabel(obj.y_label ?? ''),
    y2Label: sanitizePureDomainLabel(obj.y2_label ?? ''),
    series,
    citeRefs: parseCiteRefs(obj.cite_refs, obj.cite_ref),
  };
}

export function splitGfmRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '');
  const cells: string[] = [];
  let buf = '';
  let inCode = false;
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (ch === '`' && (i === 0 || trimmed[i - 1] !== '\\')) {
      inCode = !inCode;
      buf += ch;
    } else if (ch === '\\' && i + 1 < trimmed.length && trimmed[i + 1] === '|') {
      buf += '|';
      i += 1;
    } else if (ch === '|' && !inCode) {
      cells.push(buf.trim());
      buf = '';
    } else {
      buf += ch;
    }
  }
  cells.push(buf.trim());
  return cells;
}

export function isGfmSeparator(line: string): boolean {
  return /^\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?$/.test(line.trim());
}

function extractMirroredTables(markdownChunks: string[], msgPrefix: string): QaMirroredTable[] {
  const tables: QaMirroredTable[] = [];
  let lastHeading = '';
  let tblIndex = 0;

  for (const chunk of markdownChunks) {
    const lines = chunk.split('\n');
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const hm = line.match(/^\s*#{1,6}\s+(.+?)\s*#*$/);
      if (hm) {
        lastHeading = sanitizePureDomainLabel(hm[1].replace(/\*\*/g, ''));
        i += 1;
        continue;
      }
      if (
        i + 1 < lines.length &&
        line.trim().includes('|') &&
        isGfmSeparator(lines[i + 1])
      ) {
        const headers = splitGfmRow(line);
        i += 2;
        const rows: string[][] = [];
        while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim() !== '') {
          rows.push(splitGfmRow(lines[i]));
          i += 1;
        }
        if (headers.length >= 3 && rows.length >= 2) {
          tblIndex += 1;
          tables.push({
            id: `${msgPrefix}-tbl-${tblIndex}`,
            title: lastHeading || `定量参数与工况对比表 ${tblIndex}`,
            headers,
            rows,
          });
        }
        continue;
      }
      i += 1;
    }
  }
  return tables;
}

function normalizeModuleIdValue(raw: unknown): AtlasModuleId | null {
  if (typeof raw !== 'string') return null;
  const cleaned = raw.trim().toUpperCase();
  return cleaned in ATLAS_V1_MODULE_MAP ? (cleaned as AtlasModuleId) : null;
}

export function parseQaModuleRedirectBlock(
  rawJson: string,
): QaModuleRedirectSpec | null {
  const obj = tryParseRelaxedJson(rawJson);
  if (!obj) return null;
  const targetMod = normalizeModuleIdValue(
    obj.target_module_id ?? obj.target_module,
  );
  if (!targetMod) return null;

  const domainId =
    typeof obj.domain_id === 'string' ? obj.domain_id.trim() : '';
  if (!domainId) return null;

  const currentMod =
    normalizeModuleIdValue(obj.current_module_id ?? obj.current_module) ?? '';
  const targetMeta = ATLAS_V1_MODULE_MAP[targetMod];
  const currentMeta = currentMod ? ATLAS_V1_MODULE_MAP[currentMod] : undefined;

  const rawStatus =
    typeof obj.target_status === 'string'
      ? obj.target_status.trim().toLowerCase()
      : '';
  const targetStatus: QaRedirectActionStatus =
    rawStatus === 'mounted' || rawStatus === 'built' ? 'mounted' : 'unbuilt';

  return {
    domain_id: domainId,
    domain_name:
      typeof obj.domain_name === 'string' && obj.domain_name.trim()
        ? obj.domain_name.trim()
        : domainId,
    current_module_id: currentMod,
    current_module_name:
      typeof obj.current_module_name === 'string' && obj.current_module_name.trim()
        ? obj.current_module_name.trim()
        : currentMeta?.name ?? '全部模块',
    target_module_id: targetMod,
    target_module_name:
      typeof obj.target_module_name === 'string' && obj.target_module_name.trim()
        ? obj.target_module_name.trim()
        : targetMeta.name,
    target_status: targetStatus,
    target_version:
      typeof obj.target_version === 'string' && obj.target_version.trim()
        ? obj.target_version.trim()
        : undefined,
    target_term_count:
      typeof obj.target_term_count === 'number' &&
      Number.isFinite(obj.target_term_count)
        ? obj.target_term_count
        : undefined,
    target_session_id:
      typeof obj.target_session_id === 'string' && obj.target_session_id.trim()
        ? obj.target_session_id.trim()
        : null,
    same_module_unbuilt: obj.same_module_unbuilt === true,
    reason:
      typeof obj.reason === 'string' && obj.reason.trim()
        ? obj.reason.trim()
        : `当前问题超出所锁模块边界，应归属于 ${targetMod} ${targetMeta.name} 模块处理。`,
    question:
      typeof obj.question === 'string' ? obj.question.trim() : '',
  };
}

/**
 * Streaming-safe rich block parser for Variant B Split Research Canvas.
 * Never leaks unclosed `qa-flow`, `qa-chart`, `mermaid`, or `qa-module-redirect` fences into left-column prose.
 */
export function parseAssistantRichBlocks(
  content: string,
  msgId = 'turn',
): ParsedAssistantRichAnswer {
  if (!content) {
    return { proseBlocks: [], flowFigures: [], charts: [], tables: [] };
  }

  const lines = content.replace(/\r\n?/g, '\n').split('\n');
  const proseBlocks: QaProseBlock[] = [];
  const flowFigures: QaFlowFigure[] = [];
  const charts: QaChartFigure[] = [];
  const mdAccumulator: string[] = [];
  const allMdChunks: string[] = [];

  let figCounter = 0;
  let segCounter = 0;
  let i = 0;

  const flushMarkdown = () => {
    if (mdAccumulator.length === 0) return;
    const joined = mdAccumulator.join('\n');
    mdAccumulator.length = 0;
    if (joined.trim()) {
      allMdChunks.push(joined);
      proseBlocks.push({
        kind: 'markdown',
        key: `${msgId}-md-${segCounter++}`,
        markdown: joined,
      });
    }
  };

  while (i < lines.length) {
    const line = lines[i];
    const fenceMatch = line.match(/^\s*(```|~~~)\s*([A-Za-z0-9_-]*)\s*$/);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      const lang = (fenceMatch[2] || '').toLowerCase();
      const isRichFlow = lang === 'qa-flow' || lang === 'qa_flow';
      const isRichChart = lang === 'qa-chart' || lang === 'qa_chart';
      const isMermaid = lang === 'mermaid';
      const isRedirect =
        lang === 'qa-module-redirect' || lang === 'qa_module_redirect';

      if (isRichFlow || isRichChart || isMermaid || isRedirect) {
        flushMarkdown();
        const bodyLines: string[] = [];
        let closed = false;
        i += 1;
        while (i < lines.length) {
          if (lines[i].trim().startsWith(marker)) {
            closed = true;
            i += 1;
            break;
          }
          bodyLines.push(lines[i]);
          i += 1;
        }

        if (!closed) {
          if (isRedirect) {
            proseBlocks.push({
              kind: 'pending_redirect',
              key: `${msgId}-pending-redir-${segCounter++}`,
              label: '正在生成全景模块边界分流指引…',
            });
            continue;
          }
          proseBlocks.push({
            kind: 'pending_figure',
            key: `${msgId}-pending-${segCounter++}`,
            figureKind: isRichChart ? 'chart' : 'flow',
            label: isRichChart
              ? '正在绘制定量指标图表…'
              : '正在构建工艺与机理图解…',
          });
          continue;
        }

        const rawBody = bodyLines.join('\n');
        if (isRedirect) {
          const parsedRedirect = parseQaModuleRedirectBlock(rawBody);
          if (parsedRedirect) {
            proseBlocks.push({
              kind: 'module_redirect',
              key: `${msgId}-redirect-${segCounter++}`,
              spec: parsedRedirect,
            });
          }
        } else if (isRichFlow) {
          const nextNum = figCounter + 1;
          const figId = `${msgId}-flow-${nextNum}`;
          const parsedFlow = parseQaFlowBlock(rawBody, figId, nextNum);
          if (parsedFlow) {
            figCounter = nextNum;
            flowFigures.push(parsedFlow);
            const kpiHint =
              parsedFlow.kpis.length > 0
                ? ` · ${parsedFlow.kpis.length} 项定量指标`
                : '';
            proseBlocks.push({
              kind: 'figure_anchor',
              key: `${msgId}-anchor-${figId}`,
              figureId: figId,
              figureNumber: nextNum,
              targetTab: 'figures',
              badgeText: `图 ${nextNum} · 交互总图`,
              title: parsedFlow.title,
              summary: `${parsedFlow.steps.length} 道工序/机理节点${kpiHint} · 点击在右画板交互检视`,
            });
          }
        } else if (isMermaid) {
          const trimmedCode = rawBody.trim();
          if (trimmedCode) {
            const nextNum = figCounter + 1;
            figCounter = nextNum;
            const figId = `${msgId}-mermaid-${nextNum}`;
            const titleComment = trimmedCode.match(/^\s*%%\s*title\s*[:：]\s*(.+)$/im);
            const title = titleComment
              ? sanitizePureDomainLabel(titleComment[1])
              : '工艺与机理流程图';
            flowFigures.push({
              kind: 'mermaid',
              id: figId,
              figureNumber: nextNum,
              title,
              subtitle: '基于文献证据绘制的工艺/机理流向图',
              code: trimmedCode,
            });
            proseBlocks.push({
              kind: 'figure_anchor',
              key: `${msgId}-anchor-${figId}`,
              figureId: figId,
              figureNumber: nextNum,
              targetTab: 'figures',
              badgeText: `图 ${nextNum} · 机理流程图`,
              title,
              summary: '点击在右侧科研画板展开完整流程图解',
            });
          }
        } else if (isRichChart) {
          const nextNum = figCounter + 1;
          const figId = `${msgId}-chart-${nextNum}`;
          const parsedChart = parseQaChartBlock(rawBody, figId, nextNum);
          if (parsedChart) {
            figCounter = nextNum;
            charts.push(parsedChart);
            const seriesLabel = parsedChart.series.map((s) => s.name).join(' / ');
            proseBlocks.push({
              kind: 'figure_anchor',
              key: `${msgId}-anchor-${figId}`,
              figureId: figId,
              figureNumber: nextNum,
              targetTab: 'charts',
              badgeText: `图 ${nextNum} · 定量对比`,
              title: parsedChart.title,
              summary: `${seriesLabel}（${parsedChart.xAxis.length} 组工况梯度）`,
            });
          }
        }
        continue;
      }

      // Ordinary fenced code block: preserve verbatim inside markdown accumulator
      mdAccumulator.push(line);
      i += 1;
      while (i < lines.length) {
        mdAccumulator.push(lines[i]);
        if (lines[i].trim().startsWith(marker)) {
          i += 1;
          break;
        }
        i += 1;
      }
      continue;
    }

    mdAccumulator.push(line);
    i += 1;
  }

  flushMarkdown();
  const tables = extractMirroredTables(allMdChunks, msgId);

  return {
    proseBlocks,
    flowFigures,
    charts,
    tables,
  };
}
