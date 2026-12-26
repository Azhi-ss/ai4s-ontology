import React, { useEffect, useMemo, useRef, useState } from 'react';
import type {
  AgentBashStep,
  AgentCitation,
  AgentTraceStep,
  AgentTraceStepKind,
  AgentTurnMetrics,
} from '../../types/ontology';

export interface QaArchivalTraceBarProps {
  tools?: AgentBashStep[];
  traceSteps?: AgentTraceStep[];
  citations?: AgentCitation[];
  metrics?: AgentTurnMetrics | null;
  streaming?: boolean;
  hasAnswerProse?: boolean;
}

interface ResolvedHitTitle {
  key: string;
  title: string;
}

interface NormalizedStep {
  id: string;
  stepNo: number;
  kind: AgentTraceStepKind;
  commandSummary: string;
  durationMs: number;
  hitTitles: ResolvedHitTitle[];
  webQuery?: string;
  isRunning: boolean;
  isAborted: boolean;
  hasError: boolean;
}

interface GroupedTraceStep {
  id: string;
  firstStepNo: number;
  lastStepNo: number;
  count: number;
  kind: AgentTraceStepKind;
  summary: string;
  totalDurationMs: number;
  hitTitles: ResolvedHitTitle[];
  webQueries: string[];
  isRunning: boolean;
  isAborted: boolean;
  hasError: boolean;
}

const OPAQUE_ID_RE =
  /^(?:[A-Z]{1,6}_[A-Za-z0-9_.-]{3,}|[A-Z]{1,3}\d{1,4}|[a-f0-9]{8,})$/;

function inferKindFromRawCommand(command: string): AgentTraceStepKind {
  const cmd = (command || '').trim();
  if (cmd.includes('qa_search.py')) return '联网检索';
  if (cmd.includes('CATALOG.md') && !cmd.includes('parsed/')) return '馆藏目录';
  if (/\b(?:rg|grep|find)\b/.test(cmd) || cmd.includes('workbench.cli')) {
    return '馆藏检索';
  }
  if (cmd.includes('parsed/')) return '原文精读';
  return '数据分析';
}

function kindToClassSuffix(kind: AgentTraceStepKind): string {
  switch (kind) {
    case '馆藏目录':
      return 'catalog';
    case '馆藏检索':
      return 'search';
    case '原文精读':
      return 'read';
    case '联网检索':
      return 'web';
    default:
      return 'analysis';
  }
}

function kindToDisplayBadge(kind: AgentTraceStepKind): string {
  switch (kind) {
    case '馆藏目录':
      return '文献目录';
    case '馆藏检索':
      return '文献检索';
    case '原文精读':
      return '原文精读';
    case '联网检索':
      return '外部检索';
    default:
      return '核验整理';
  }
}

function kindToLiveVerb(kind: AgentTraceStepKind): string {
  switch (kind) {
    case '馆藏目录':
      return '正在查阅领域文献目录';
    case '馆藏检索':
      return '正在检索本地文献';
    case '原文精读':
      return '正在精读文献段落';
    case '联网检索':
      return '正在检索外部学术来源';
    default:
      return '正在核验引文与数据';
  }
}

function formatShortBookTitle(title: string, maxLen = 28): string {
  const clean = title.replace(/\s+/g, ' ').trim();
  if (clean === '领域文献目录') return clean;
  const body = clean.length > maxLen ? `${clean.slice(0, maxLen - 1).trimEnd()}…` : clean;
  return body.startsWith('《') ? body : `《${body}》`;
}

function isGenericSummary(summary: string): boolean {
  const s = (summary || '').trim();
  return (
    !s ||
    s === '执行领域知识核查' ||
    s === '核查领域文献与数据' ||
    s === '整理并核验本轮引文出处台账 (citations.json)'
  );
}

function formatDurationCompact(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return '';
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.round(ms)} ms`;
}

function aggregateSteps(steps: NormalizedStep[]): GroupedTraceStep[] {
  const groups: GroupedTraceStep[] = [];
  for (const st of steps) {
    const prev = groups[groups.length - 1];
    const canMergeSameKind =
      prev &&
      !prev.isRunning &&
      !st.isRunning &&
      !prev.isAborted &&
      !st.isAborted &&
      prev.kind === st.kind &&
      (st.kind === '原文精读' ||
        st.kind === '馆藏目录' ||
        (st.kind === '数据分析' &&
          (isGenericSummary(prev.summary) || isGenericSummary(st.commandSummary))) ||
        (st.kind === '馆藏检索' &&
          !prev.webQueries.length &&
          !st.webQuery &&
          prev.summary === st.commandSummary));

    if (canMergeSameKind && prev) {
      prev.lastStepNo = st.stepNo;
      prev.count += 1;
      prev.totalDurationMs += st.durationMs;
      prev.hasError = prev.hasError || st.hasError;
      const seenTitles = new Set(prev.hitTitles.map((h) => h.title));
      for (const h of st.hitTitles) {
        if (!seenTitles.has(h.title)) {
          seenTitles.add(h.title);
          prev.hitTitles.push(h);
        }
      }
      if (st.webQuery && !prev.webQueries.includes(st.webQuery)) {
        prev.webQueries.push(st.webQuery);
      }
      if (prev.kind === '原文精读' && prev.hitTitles.length > 0) {
        const realBooks = prev.hitTitles.filter((h) => h.title !== '领域文献目录');
        if (realBooks.length > 1) {
          prev.summary = `查阅${formatShortBookTitle(realBooks[0].title, 22)}等 ${realBooks.length} 篇文献`;
        } else if (realBooks.length === 1) {
          prev.summary = `精读${formatShortBookTitle(realBooks[0].title, 26)}（${prev.count} 处段落）`;
        }
      } else if (prev.kind === '数据分析') {
        const realBooks = prev.hitTitles.filter((h) => h.title !== '领域文献目录');
        prev.summary =
          realBooks.length > 0
            ? `核验${formatShortBookTitle(realBooks[0].title, 22)}等 ${realBooks.length} 篇文献引文`
            : `完成 ${prev.count} 项领域数据与引文核验`;
      }
      continue;
    }

    let cleanSummary = st.commandSummary;
    if (cleanSummary === '执行领域知识核查') {
      cleanSummary =
        st.hitTitles.length > 0
          ? `核查${formatShortBookTitle(st.hitTitles[0].title, 24)}等资料`
          : '核查本地领域文献与数据';
    } else if (cleanSummary.includes('citations.json')) {
      cleanSummary = '核验本轮引文出处记录';
    }

    groups.push({
      id: st.id,
      firstStepNo: st.stepNo,
      lastStepNo: st.stepNo,
      count: 1,
      kind: st.kind,
      summary: cleanSummary,
      totalDurationMs: st.durationMs,
      hitTitles: [...st.hitTitles],
      webQueries: st.webQuery ? [st.webQuery] : [],
      isRunning: st.isRunning,
      isAborted: st.isAborted,
      hasError: st.hasError,
    });
  }
  return groups;
}

export const QaArchivalTraceBar: React.FC<QaArchivalTraceBarProps> = ({
  tools = [],
  traceSteps = [],
  citations = [],
  metrics,
  streaming = false,
  hasAnswerProse = false,
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const prevStreamingRef = useRef(streaming);
  const prevProseRef = useRef(hasAnswerProse);

  useEffect(() => {
    const proseJustStarted = !prevProseRef.current && hasAnswerProse;
    const justFinished = prevStreamingRef.current && !streaming;
    if (proseJustStarted || justFinished) {
      setIsOpen(false);
    }
    prevProseRef.current = hasAnswerProse;
    prevStreamingRef.current = streaming;
  }, [streaming, hasAnswerProse]);

  const stepCount = Math.max(tools.length, traceSteps.length);

  const citationTitleBySid = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of citations) {
      if (c.source_type === 'web' || c.citation_type === 'web') continue;
      const title = (c.title || c.source_title || c.name || '').trim();
      if (!title) continue;
      for (const sid of [c.canonical_source_id, c.source_id]) {
        const clean = (sid || '').trim();
        if (clean) {
          map.set(clean, title);
          map.set(clean.toLowerCase(), title);
        }
      }
    }
    return map;
  }, [citations]);

  const { mergedSteps, groupedSteps, libDocCount, externalCount, citationCount } =
    useMemo(() => {
      const normalized: NormalizedStep[] = Array.from({ length: stepCount }, (_, idx) => {
        const rawTool = tools[idx];
        const structured = traceSteps[idx] ?? rawTool?.trace_step;
        const kind = structured?.kind ?? inferKindFromRawCommand(rawTool?.command ?? '');
        const commandSummary =
          structured?.command_summary ||
          rawTool?.description ||
          '核查本地领域文献与数据';
        const durationMs = structured?.duration_ms ?? rawTool?.duration_ms ?? 0;
        const webQuery = structured?.web_query;
        const isRunning = rawTool?.status === 'running' && streaming;
        const isAborted =
          rawTool?.status === 'aborted' || (rawTool?.status === 'running' && !streaming);
        const exitCode = rawTool?.exit_code ?? 0;

        const titleBySid = new Map<string, string>();
        for (const ht of structured?.library_hit_titles ?? []) {
          if (ht?.source_id && ht?.title) {
            titleBySid.set(ht.source_id, ht.title);
          }
        }

        const hitTitles: ResolvedHitTitle[] = [];
        const seenTitle = new Set<string>();
        const rawHits = kind === '馆藏目录' ? [] : (structured?.library_hits ?? []);
        for (const sid of rawHits) {
          const cleanSid = (sid || '').trim();
          if (!cleanSid || cleanSid.toUpperCase() === 'S0') continue;
          const mapped =
            titleBySid.get(cleanSid) ||
            citationTitleBySid.get(cleanSid) ||
            citationTitleBySid.get(cleanSid.toLowerCase()) ||
            (OPAQUE_ID_RE.test(cleanSid) ? '领域文献目录' : cleanSid);
          if (seenTitle.has(mapped)) continue;
          seenTitle.add(mapped);
          hitTitles.push({ key: cleanSid, title: mapped });
        }

        return {
          id: rawTool?.id ?? `step-${idx + 1}`,
          stepNo: structured?.step ?? idx + 1,
          kind,
          commandSummary,
          durationMs,
          hitTitles,
          webQuery,
          isRunning,
          isAborted,
          hasError: !isRunning && !isAborted && exitCode !== 0,
        };
      });

      const docTitles = new Set<string>();
      for (const st of normalized) {
        for (const h of st.hitTitles) {
          if (h.title !== '领域文献目录') docTitles.add(h.title);
        }
      }
      for (const c of citations) {
        if (c.source_type !== 'web' && c.citation_type !== 'web') {
          const t = (c.title || c.source_title || c.canonical_source_id || c.source_id || '').trim();
          if (t && t.toUpperCase() !== 'S0') docTitles.add(t);
        }
      }

      const webCiteCount = citations.filter(
        (c) => c.source_type === 'web' || c.citation_type === 'web',
      ).length;
      const webStepCount = normalized.filter((s) => s.kind === '联网检索').length;

      return {
        mergedSteps: normalized,
        groupedSteps: aggregateSteps(normalized),
        libDocCount: docTitles.size,
        externalCount: Math.max(webCiteCount, webStepCount),
        citationCount: citations.length,
      };
    }, [stepCount, tools, traceSteps, citations, streaming, citationTitleBySid]);

  if (stepCount === 0) return null;

  const runningStep = streaming ? mergedSteps.find((s) => s.isRunning) : undefined;
  const hasAbortedStep = mergedSteps.some((s) => s.isAborted);

  const totalSec =
    metrics?.elapsed_sec !== undefined
      ? metrics.elapsed_sec.toFixed(1)
      : (
          mergedSteps.reduce((acc, s) => acc + s.durationMs, 0) / 1000
        ).toFixed(1);

  const doneSummaryParts: string[] = [];
  if (libDocCount > 0) {
    doneSummaryParts.push(`已查阅 ${libDocCount} 篇文献`);
  } else {
    doneSummaryParts.push(`已完成 ${groupedSteps.length} 项文献核查`);
  }
  if (citationCount > 0) {
    doneSummaryParts.push(`核验 ${citationCount} 处引文`);
  }
  if (externalCount > 0) {
    doneSummaryParts.push(`联网补充 ${externalCount} 条`);
  }
  doneSummaryParts.push(`${totalSec}s`);

  const capsuleText =
    streaming && runningStep
      ? `${kindToLiveVerb(runningStep.kind)}：${
          isGenericSummary(runningStep.commandSummary)
            ? '检索本地领域资料'
            : runningStep.commandSummary
        }…`
      : streaming
        ? hasAnswerProse
          ? `已完成检索（${doneSummaryParts.join(' · ')}）`
          : `已完成 ${groupedSteps.length} 项文献检索，正在整理回答…`
        : hasAbortedStep
          ? `已停止 · 已完成 ${groupedSteps.length} 项查阅`
          : doneSummaryParts.join(' · ');

  return (
    <details
      className={`qa-archival-trace ${streaming ? 'is-streaming' : ''}`}
      data-testid="agent-tool-trace"
      open={isOpen}
      onToggle={(e) => setIsOpen(e.currentTarget.open)}
    >
      <summary className="qa-archival-trace-summary" data-testid="qa-trace-toggle">
        <span className="qa-trace-summary-left">
          <span
            className={`qa-trace-dot ${streaming && runningStep ? 'is-pulsing' : ''}`}
            aria-hidden="true"
          />
          <span className="qa-trace-capsule-text wrap-anywhere">{capsuleText}</span>
        </span>
        <span className="qa-trace-summary-right">
          {streaming && runningStep ? (
            <span className="qa-trace-live-pill">检索中</span>
          ) : hasAbortedStep ? (
            <span className="tag tag-warning" data-testid="qa-trace-aborted-pill">
              已停止
            </span>
          ) : (
            <span className="qa-trace-expand-label">
              {isOpen ? '收起明细' : '展开明细'}
            </span>
          )}
          <span className="qa-trace-chevron" aria-hidden="true">
            ▾
          </span>
        </span>
      </summary>

      <div
        className="qa-archival-trace-details"
        data-testid="agent-tool-trace-details"
      >
        {groupedSteps.map((st, idx) => {
          const durText = formatDurationCompact(st.totalDurationMs);
          return (
            <div
              key={st.id}
              className="qa-trace-step-card"
              data-testid={`qa-trace-step-${idx + 1}`}
            >
              <div className="qa-trace-step-head">
                <span className="qa-trace-step-num">
                  {String(idx + 1).padStart(2, '0')}
                </span>
                <span
                  className={`qa-trace-kind-badge is-${kindToClassSuffix(st.kind)}`}
                  data-testid="qa-trace-step-kind"
                >
                  {kindToDisplayBadge(st.kind)}
                </span>
                <span className="qa-trace-step-summary wrap-anywhere">
                  {st.summary}
                </span>
                <span className="qa-trace-step-meta">
                  {st.count > 1 && (
                    <span className="qa-trace-group-count">×{st.count}</span>
                  )}
                  {st.isRunning ? (
                    <span className="qa-trace-exit-tag is-running">进行中</span>
                  ) : st.isAborted ? (
                    <span className="qa-trace-exit-tag is-err">已停止</span>
                  ) : st.hasError ? (
                    <span className="qa-trace-exit-tag is-err">未命中</span>
                  ) : null}
                  {durText && !st.isRunning && !st.isAborted && (
                    <span className="qa-trace-ms">{durText}</span>
                  )}
                </span>
              </div>

              {(st.hitTitles.length > 0 || st.webQueries.length > 0) && (
                <div className="qa-trace-hits-row">
                  {st.hitTitles.slice(0, 6).map((hit) => (
                    <span
                      key={`${st.id}-${hit.key}`}
                      className="qa-trace-hit-pill"
                      title={hit.title}
                      data-testid="qa-trace-hit-title"
                    >
                      {formatShortBookTitle(hit.title)}
                    </span>
                  ))}
                  {st.hitTitles.length > 6 && (
                    <span className="qa-trace-hit-pill is-more">
                      +{st.hitTitles.length - 6} 篇
                    </span>
                  )}
                  {st.webQueries.map((wq) => (
                    <span key={wq} className="qa-trace-hit-pill is-web" title={wq}>
                      检索词：{wq}
                    </span>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </details>
  );
};
