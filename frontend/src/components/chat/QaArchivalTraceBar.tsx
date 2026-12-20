import React from 'react';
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
}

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

function sanitizeClientRawCommand(raw: string): string {
  return (raw || '')
    .split('\n')[0]
    .replace(/\/(?:Users|home|var|private|tmp)\/[^\s"']*?\/domains\//g, 'domains/')
    .replace(/(?:\/private)?\/var\/folders\/[^\s"':;]+/g, '$TMPDIR')
    .replace(/\/tmp\/[^\s"':;]+/g, '$TMPDIR')
    .replace(/\/(?:Users|home)\/[^\s"':;]+/g, '<workspace>')
    .slice(0, 160);
}

function kindToLiveVerb(kind: AgentTraceStepKind): string {
  switch (kind) {
    case '馆藏目录':
      return '正在查阅馆藏文献目录';
    case '馆藏检索':
      return '正在检索馆藏文献';
    case '原文精读':
      return '正在精读文献段落';
    case '联网检索':
      return '正在检索外部学术来源';
    default:
      return '正在核验数据与引文';
  }
}

export const QaArchivalTraceBar: React.FC<QaArchivalTraceBarProps> = ({
  tools = [],
  traceSteps = [],
  citations = [],
  metrics,
  streaming = false,
}) => {
  const stepCount = Math.max(tools.length, traceSteps.length);
  if (stepCount === 0) return null;

  const mergedSteps = Array.from({ length: stepCount }, (_, idx) => {
    const rawTool = tools[idx];
    const structured = traceSteps[idx] ?? rawTool?.trace_step;
    const kind = structured?.kind ?? inferKindFromRawCommand(rawTool?.command ?? '');
    const commandSummary =
      structured?.command_summary ||
      rawTool?.description ||
      (rawTool?.command ?? '').split('\n')[0].slice(0, 110);
    const durationMs = structured?.duration_ms ?? rawTool?.duration_ms;
    const libraryHits = structured?.library_hits ?? [];
    const webQuery = structured?.web_query;
    const isRunning = rawTool?.status === 'running' && streaming;
    const isAborted =
      rawTool?.status === 'aborted' || (rawTool?.status === 'running' && !streaming);
    const exitCode = rawTool?.exit_code ?? 0;

    return {
      id: rawTool?.id ?? `step-${idx + 1}`,
      stepNo: structured?.step ?? idx + 1,
      kind,
      commandSummary,
      rawCommand: rawTool?.command ?? '',
      description: rawTool?.description ?? '',
      durationMs,
      libraryHits,
      webQuery,
      isRunning,
      isAborted,
      exitCode,
    };
  });

  const runningStep = streaming ? mergedSteps.find((s) => s.isRunning) : undefined;
  const hasAbortedStep = mergedSteps.some((s) => s.isAborted);
  const latestWithDesc = [...mergedSteps].reverse().find((s) => Boolean(s.description));

  const libDocSet = new Set<string>();
  for (const st of mergedSteps) {
    for (const hit of st.libraryHits) {
      if (hit && hit.toUpperCase() !== 'S0') libDocSet.add(hit);
    }
  }
  for (const c of citations) {
    if (c.source_type !== 'web' && c.citation_type !== 'web') {
      const sid = (c.canonical_source_id || c.source_id || '').trim();
      if (sid && sid.toUpperCase() !== 'S0') libDocSet.add(sid);
    }
  }

  const webCiteCount = citations.filter(
    (c) => c.source_type === 'web' || c.citation_type === 'web',
  ).length;
  const webStepCount = mergedSteps.filter((s) => s.kind === '联网检索').length;
  const externalCount = Math.max(webCiteCount, webStepCount);

  const totalSec =
    metrics?.elapsed_sec !== undefined
      ? metrics.elapsed_sec.toFixed(1)
      : (
          mergedSteps.reduce((acc, s) => acc + (s.durationMs ?? 0), 0) / 1000
        ).toFixed(1);

  const capsuleText =
    streaming && runningStep
      ? `${kindToLiveVerb(runningStep.kind)}：${runningStep.description || runningStep.commandSummary}…`
      : streaming
        ? `已执行 ${stepCount} 步检索，正在整理回答…`
        : hasAbortedStep
          ? `已停止 · 已执行 ${stepCount} 步查阅（未完成）`
          : `已核查 ${libDocSet.size} 篇馆藏文献 · 检索 ${externalCount} 条外部来源 · ${stepCount} 步查阅 (${totalSec}s)`;

  return (
    <details
      className={`qa-archival-trace ${streaming ? 'is-streaming' : ''}`}
      data-testid="agent-tool-trace"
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
            <span className="qa-trace-live-pill">执行中</span>
          ) : hasAbortedStep ? (
            <span className="tag tag-warning" data-testid="qa-trace-aborted-pill">
              已停止
            </span>
          ) : null}
          <span className="qa-trace-chevron" aria-hidden="true">
            ▾
          </span>
        </span>
      </summary>

      <div
        className="qa-archival-trace-details"
        data-testid="agent-tool-trace-details"
      >
        {latestWithDesc && (
          <div className="qa-trace-latest-note">{latestWithDesc.description}</div>
        )}
        {mergedSteps.map((st) => (
          <div
            key={st.id}
            className="qa-trace-step-card"
            data-testid={`qa-trace-step-${st.stepNo}`}
          >
            <div className="qa-trace-step-head">
              <span className="qa-trace-step-num">
                #{String(st.stepNo).padStart(2, '0')}
              </span>
              <span
                className={`qa-trace-kind-badge is-${kindToClassSuffix(st.kind)}`}
                data-testid="qa-trace-step-kind"
              >
                {st.kind}
              </span>
              <span className="qa-trace-step-summary wrap-anywhere">
                {st.commandSummary}
              </span>
              <span className="qa-trace-step-meta">
                <span
                  className={`qa-trace-exit-tag ${
                    st.isRunning
                      ? 'is-running'
                      : st.isAborted
                        ? 'is-err'
                        : st.exitCode === 0
                          ? 'is-ok'
                          : 'is-err'
                  }`}
                >
                  {st.isRunning ? '运行中' : st.isAborted ? '已停止' : `exit ${st.exitCode}`}
                </span>
                {st.durationMs !== undefined && !st.isRunning && !st.isAborted && (
                  <span className="qa-trace-ms">{st.durationMs} ms</span>
                )}
              </span>
            </div>

            {st.description && st.description !== st.commandSummary && (
              <div className="qa-trace-step-desc wrap-anywhere">{st.description}</div>
            )}

            {st.rawCommand &&
              !st.rawCommand.includes('citations.json') &&
              sanitizeClientRawCommand(st.rawCommand) !== st.commandSummary && (
                <code className="qa-trace-raw-cmd wrap-anywhere">
                  $ {sanitizeClientRawCommand(st.rawCommand)}
                </code>
              )}

            {(st.libraryHits.length > 0 || st.webQuery) && (
              <div className="qa-trace-hits-row">
                {st.libraryHits.map((sid) => (
                  <span key={sid} className="qa-trace-hit-pill">
                    馆藏 {sid}
                  </span>
                ))}
                {st.webQuery && (
                  <span className="qa-trace-hit-pill is-web">
                    检索词：{st.webQuery}
                  </span>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </details>
  );
};
