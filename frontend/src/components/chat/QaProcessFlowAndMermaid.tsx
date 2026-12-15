import React, { useEffect, useMemo, useState } from 'react';
import type { AgentCitation } from '../../types/ontology';
import { SAFE_HTTP_URL_RE } from './ChatEvidenceSidebar';
import { QaCitationPopoverBadge, QaMathFormula } from './QaMathAndCitation';
import {
  sanitizePureDomainLabel,
  type QaMermaidSpec,
  type QaProcessFlowSpec,
} from './qaRichBlocksParser';

const INLINE_MATH_RE =
  /(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)\$(?![0-9])|\\\(\s*([\s\S]+?)\s*\\\)/g;

export function renderTextWithInlineMath(
  text: string,
  keyPrefix: string,
): React.ReactNode[] {
  if (!text) return [];
  const out: React.ReactNode[] = [];
  const regex = new RegExp(INLINE_MATH_RE.source, 'g');
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let tokenNo = 0;

  while ((match = regex.exec(text)) !== null) {
    const candidate = (match[1] ?? match[2] ?? '').trim();
    const isLikelyMath =
      Boolean(match[2]) ||
      /[\\^_=<>±×÷→⇌∆Δα-ωΑ-Ω{}]/.test(candidate) ||
      /[A-Za-z]/.test(candidate);
    if (!isLikelyMath) continue;

    if (match.index > lastIdx) {
      out.push(text.slice(lastIdx, match.index));
    }
    out.push(
      <QaMathFormula
        key={`${keyPrefix}-m-${tokenNo++}`}
        tex={candidate}
        displayMode={false}
      />,
    );
    lastIdx = regex.lastIndex;
  }

  if (lastIdx < text.length) {
    out.push(text.slice(lastIdx));
  }
  return out;
}

export interface QaProcessFlowCardProps {
  spec: QaProcessFlowSpec;
  citations: AgentCitation[];
  highlightedRef: number | null;
  getDomainDisplayName: (domainId: string) => string;
  onHighlightRef: (refNum: number) => void;
  onOpenLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
}

export const QaProcessFlowCard: React.FC<QaProcessFlowCardProps> = ({
  spec,
  citations,
  highlightedRef,
  getDomainDisplayName,
  onHighlightRef,
  onOpenLiterature,
}) => {
  const [selectedStepIdx, setSelectedStepIdx] = useState<number>(0);

  useEffect(() => {
    setSelectedStepIdx(0);
  }, [spec.id]);

  const activeIdx =
    selectedStepIdx >= 0 && selectedStepIdx < spec.steps.length ? selectedStepIdx : 0;
  const activeStep = spec.steps[activeIdx];

  const primaryCite = useMemo(() => {
    for (const r of activeStep?.citeRefs ?? []) {
      const found = citations.find((c, idx) => (c.ref ?? idx + 1) === r);
      if (found) return found;
    }
    return undefined;
  }, [activeStep, citations]);

  const primaryIsWeb =
    primaryCite?.source_type === 'web' || primaryCite?.citation_type === 'web';
  const primarySafeUrl =
    primaryIsWeb && primaryCite?.url && SAFE_HTTP_URL_RE.test(primaryCite.url.trim())
      ? primaryCite.url.trim()
      : '';
  const primarySourceId = (
    primaryCite?.canonical_source_id ||
    primaryCite?.source_id ||
    ''
  ).trim();

  if (!activeStep) return null;

  return (
    <article
      id={`qa-canvas-figure-${spec.id}`}
      className="qa-canvas-card qa-flow-card"
      data-testid="qa-process-flow-card"
    >
      <header className="qa-canvas-card-header">
        <div className="qa-canvas-title-block">
          <span className="qa-figure-eyebrow">
            FIG. {String(spec.figureNumber).padStart(2, '0')} · PROCESS &amp; MECHANISM
          </span>
          <h4 className="qa-canvas-card-title">{spec.title}</h4>
          {spec.subtitle && <p className="qa-canvas-card-subtitle">{spec.subtitle}</p>}
        </div>
        <span className="qa-canvas-hint-pill">点击节点切换工序详情</span>
      </header>

      <div className="qa-flow-stage-box">
        <div className="qa-flow-track" role="tablist" aria-label={spec.title}>
          {spec.steps.map((step, idx) => {
            const isSelected = idx === activeIdx;
            return (
              <React.Fragment key={step.id}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  data-testid={`qa-flow-node-${idx}`}
                  className={`qa-flow-node ${isSelected ? 'is-selected' : ''}`}
                  onClick={() => setSelectedStepIdx(idx)}
                >
                  <span className="qa-flow-node-top">
                    <span className="qa-flow-node-stage">{step.stage}</span>
                    {step.window && (
                      <span className="qa-flow-node-window">
                        {renderTextWithInlineMath(step.window, `${step.id}-w`)}
                      </span>
                    )}
                  </span>
                  <strong className="qa-flow-node-title">
                    {renderTextWithInlineMath(step.title, `${step.id}-t`)}
                  </strong>
                  {step.summary && (
                    <span className="qa-flow-node-summary">
                      {renderTextWithInlineMath(step.summary, `${step.id}-s`)}
                    </span>
                  )}
                </button>

                {idx < spec.steps.length - 1 && (
                  <div className="qa-flow-connector" aria-hidden="true">
                    <svg
                      viewBox="0 0 28 14"
                      className="qa-flow-arrow-svg"
                      preserveAspectRatio="none"
                    >
                      <line
                        x1="1"
                        y1="7"
                        x2="21"
                        y2="7"
                        stroke="var(--sa-explicit)"
                        strokeWidth="1.6"
                      />
                      <polygon
                        points="20,3 27,7 20,11"
                        fill="var(--sa-explicit)"
                      />
                    </svg>
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>
      </div>

      <div className="qa-flow-inspector" data-testid="qa-flow-inspector">
        <div className="qa-flow-inspector-head">
          <div className="qa-flow-inspector-title">
            <span className="qa-inspector-stage-tag">{activeStep.stage}</span>
            <strong>{renderTextWithInlineMath(activeStep.title, `${activeStep.id}-it`)}</strong>
            {activeStep.citeRefs.map((refNo) => (
              <QaCitationPopoverBadge
                key={refNo}
                refNum={refNo}
                citations={citations}
                isHighlighted={highlightedRef === refNo}
                getDomainDisplayName={getDomainDisplayName}
                onHighlightRef={onHighlightRef}
                onOpenLiterature={onOpenLiterature}
              />
            ))}
          </div>

          <div className="qa-flow-inspector-actions">
            {primaryCite && !primaryIsWeb && primarySourceId && (
              <button
                type="button"
                className="qa-popover-action-btn"
                data-testid="qa-flow-open-source-btn"
                onClick={() => onOpenLiterature(primaryCite, 'text')}
              >
                调阅馆藏原文 ({primarySourceId})
              </button>
            )}
            {primaryCite && primaryIsWeb && primarySafeUrl && (
              <a
                href={primarySafeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="qa-popover-action-link"
                data-testid="qa-flow-open-web-link"
              >
                打开外源 ↗
              </a>
            )}
          </div>
        </div>

        <div className="qa-flow-spec-grid" data-testid="qa-flow-spec-grid">
          <div className="qa-flow-spec-cell">
            <span className="qa-spec-label">输入物料 / 前驱体</span>
            <span className="qa-spec-value">
              {renderTextWithInlineMath(activeStep.inputs, `${activeStep.id}-in`)}
            </span>
          </div>
          <div className="qa-flow-spec-cell">
            <span className="qa-spec-label">核心装备与边界</span>
            <span className="qa-spec-value">
              {renderTextWithInlineMath(activeStep.equipment, `${activeStep.id}-eq`)}
            </span>
          </div>
          <div className="qa-flow-spec-cell">
            <span className="qa-spec-label">关键控温 / 工况窗口</span>
            <span className="qa-spec-value">
              {renderTextWithInlineMath(activeStep.control, `${activeStep.id}-ct`)}
            </span>
          </div>
          <div className="qa-flow-spec-cell">
            <span className="qa-spec-label">输出与交接准则</span>
            <span className="qa-spec-value">
              {renderTextWithInlineMath(activeStep.outputs, `${activeStep.id}-out`)}
            </span>
          </div>
        </div>
      </div>

      {spec.kpis.length > 0 && (
        <div className="qa-kpi-grid" data-testid="qa-flow-kpis">
          {spec.kpis.map((kpi) => (
            <div key={kpi.id} className="qa-kpi-card" data-testid="qa-kpi-card">
              <div className="qa-kpi-top">
                <span className="qa-kpi-label">{kpi.label}</span>
                {typeof kpi.citeRef === 'number' && (
                  <QaCitationPopoverBadge
                    refNum={kpi.citeRef}
                    citations={citations}
                    isHighlighted={highlightedRef === kpi.citeRef}
                    getDomainDisplayName={getDomainDisplayName}
                    onHighlightRef={onHighlightRef}
                    onOpenLiterature={onOpenLiterature}
                  />
                )}
              </div>
              <div className="qa-kpi-value">
                {renderTextWithInlineMath(kpi.value, `${kpi.id}-v`)}
              </div>
              {kpi.note && (
                <span className="qa-kpi-note">
                  {renderTextWithInlineMath(kpi.note, `${kpi.id}-n`)}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </article>
  );
};

interface ParsedMermaidGraph {
  direction: 'LR' | 'TD';
  nodes: Array<{ id: string; label: string }>;
  edges: Array<{ from: string; to: string; label: string }>;
}

function parseMermaidFlowchart(code: string): ParsedMermaidGraph {
  const lines = code
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('%%'));

  let direction: 'LR' | 'TD' = 'LR';
  const nodeMap = new Map<string, string>();
  const edges: Array<{ from: string; to: string; label: string }> = [];

  const registerToken = (rawToken: string): string | null => {
    const tok = rawToken.trim();
    if (!tok) return null;
    const m = tok.match(
      /^([A-Za-z0-9_]+)\s*(?:\["?([^"\]]+)"?\]|\("?([^")]+)"?\)|\{"?([^"}]+)"?\}|\[\("?([^")]+)"?\)\])?$/,
    );
    if (!m) {
      const clean = sanitizePureDomainLabel(tok.replace(/^["'\u201c\u201d]|["'\u201c\u201d]$/g, ''));
      if (!clean) return null;
      if (!nodeMap.has(clean)) nodeMap.set(clean, clean);
      return clean;
    }
    const id = m[1];
    const rawLabel = m[2] || m[3] || m[4] || m[5] || '';
    const cleanLabel = sanitizePureDomainLabel(
      rawLabel.replace(/<br\s*\/?>/gi, ' · ').replace(/\\n/g, ' · '),
    );
    if (cleanLabel || !nodeMap.has(id)) {
      nodeMap.set(id, cleanLabel || id);
    }
    return id;
  };

  for (const line of lines) {
    const dirMatch = line.match(/^(?:flowchart|graph)\s+(LR|RL|TD|TB|BT)\b/i);
    if (dirMatch) {
      const d = dirMatch[1].toUpperCase();
      direction = d === 'TD' || d === 'TB' || d === 'BT' ? 'TD' : 'LR';
      continue;
    }
    if (/^(?:subgraph|end|classDef|class|style|linkStyle)\b/i.test(line)) {
      continue;
    }

    const edgeMatch = line.match(
      /^(.+?)\s*(?:--+>|==+>|\.-+>)\s*(?:\|([^|]+)\|\s*)?(.+)$/,
    );
    if (edgeMatch) {
      const fromId = registerToken(edgeMatch[1]);
      const edgeLabel = sanitizePureDomainLabel(edgeMatch[2] ?? '');
      const toId = registerToken(edgeMatch[3]);
      if (fromId && toId) {
        edges.push({ from: fromId, to: toId, label: edgeLabel });
      }
      continue;
    }

    registerToken(line);
  }

  return {
    direction,
    nodes: Array.from(nodeMap.entries()).map(([id, label]) => ({ id, label })),
    edges,
  };
}

export const QaMermaidCard: React.FC<{ spec: QaMermaidSpec }> = ({ spec }) => {
  const parsed = useMemo(() => parseMermaidFlowchart(spec.code), [spec.code]);

  return (
    <article
      id={`qa-canvas-figure-${spec.id}`}
      className="qa-canvas-card qa-mermaid-card"
      data-testid="qa-mermaid-card"
    >
      <header className="qa-canvas-card-header">
        <div className="qa-canvas-title-block">
          <span className="qa-figure-eyebrow">
            FIG. {String(spec.figureNumber).padStart(2, '0')} · FLOWCHART
          </span>
          <h4 className="qa-canvas-card-title">{spec.title}</h4>
          {spec.subtitle && <p className="qa-canvas-card-subtitle">{spec.subtitle}</p>}
        </div>
      </header>

      {parsed.nodes.length >= 2 ? (
        <div
          className={`qa-mermaid-stage is-${parsed.direction.toLowerCase()}`}
          data-testid="qa-mermaid-rendered"
        >
          {parsed.edges.length > 0 ? (
            <div className="qa-mermaid-edge-list">
              {parsed.edges.map((ed, idx) => {
                const fromLabel =
                  parsed.nodes.find((n) => n.id === ed.from)?.label ?? ed.from;
                const toLabel =
                  parsed.nodes.find((n) => n.id === ed.to)?.label ?? ed.to;
                return (
                  <div key={`${ed.from}-${ed.to}-${idx}`} className="qa-mermaid-edge-row">
                    <div className="qa-mermaid-node-box">{fromLabel}</div>
                    <div className="qa-mermaid-arrow-col">
                      {ed.label && (
                        <span className="qa-mermaid-edge-label">{ed.label}</span>
                      )}
                      <svg
                        viewBox="0 0 36 12"
                        className="qa-flow-arrow-svg"
                        aria-hidden="true"
                      >
                        <line
                          x1="1"
                          y1="6"
                          x2="28"
                          y2="6"
                          stroke="var(--sa-explicit)"
                          strokeWidth="1.6"
                        />
                        <polygon points="27,2 35,6 27,10" fill="var(--sa-explicit)" />
                      </svg>
                    </div>
                    <div className="qa-mermaid-node-box">{toLabel}</div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="qa-mermaid-nodes-wrap">
              {parsed.nodes.map((n) => (
                <div key={n.id} className="qa-mermaid-node-box">
                  {n.label}
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <pre className="md-code-block">{spec.code}</pre>
      )}
    </article>
  );
};
