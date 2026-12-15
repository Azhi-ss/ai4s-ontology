import React from 'react';
import type { AgentCitation, AgentScope } from '../../types/ontology';
import { ChatEvidenceSidebar, isPlaceholderSource } from './ChatEvidenceSidebar';
import { QaMirroredTableCard, QaScientificChartCard } from './QaChartAndTableCards';
import { QaMermaidCard, QaProcessFlowCard } from './QaProcessFlowAndMermaid';
import type {
  ParsedAssistantRichAnswer,
  ResearchCanvasTabId,
} from './qaRichBlocksParser';

const SAFE_EXTERNAL_URL_RE = /^https?:\/\//i;

export function countVisibleCitations(citations: AgentCitation[]): number {
  return citations.filter((cite) => {
    const isWeb = cite.source_type === 'web' || cite.citation_type === 'web';
    if (isWeb) return Boolean(cite.url && SAFE_EXTERNAL_URL_RE.test(cite.url.trim()));
    const hasPaperSource = Boolean(
      (cite.canonical_source_id || cite.source_id || cite.doi || '').trim(),
    );
    if (!hasPaperSource) return false;
    return !isPlaceholderSource(cite.source_id, cite.doi, cite.source_note);
  }).length;
}

export function resolveDefaultCanvasTab(
  parsed: ParsedAssistantRichAnswer,
): ResearchCanvasTabId {
  const n = parsed.flowFigures.length;
  const m = parsed.charts.length + parsed.tables.length;
  if (n > 0) return 'figures';
  if (m > 0) return 'charts';
  return 'citations';
}

export interface QaResearchCanvasProps {
  activeTab: ResearchCanvasTabId;
  onSelectTab: (tab: ResearchCanvasTabId) => void;
  parsedRich: ParsedAssistantRichAnswer;
  activeCitations: AgentCitation[];
  hasAssistantTurn: boolean;
  isStreamingTurn: boolean;
  boundTurnLabel?: string | null;
  onResetToLatestTurn?: () => void;
  highlightedRef: number | null;
  selectedScopes: AgentScope[];
  domainId: string;
  getDomainDisplayName: (domainId: string) => string;
  onHighlightRef: (refNum: number) => void;
  onOpenCitationLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
}

export const QaResearchCanvas: React.FC<QaResearchCanvasProps> = ({
  activeTab,
  onSelectTab,
  parsedRich,
  activeCitations,
  hasAssistantTurn,
  isStreamingTurn,
  boundTurnLabel,
  onResetToLatestTurn,
  highlightedRef,
  selectedScopes,
  domainId,
  getDomainDisplayName,
  onHighlightRef,
  onOpenCitationLiterature,
}) => {
  const figureCount = parsedRich.flowFigures.length;
  const chartCount = parsedRich.charts.length + parsedRich.tables.length;
  const citationCount = countVisibleCitations(activeCitations);

  return (
    <aside
      className="qa-research-canvas"
      data-testid="qa-research-canvas"
      aria-label="科研图解与证据大画板"
    >
      <div className="qa-canvas-header">
        <div
          className="qa-canvas-tabs"
          role="tablist"
          aria-label="科研画板标签页"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'figures'}
            data-testid="qa-canvas-tab-figures"
            className={`qa-canvas-tab ${activeTab === 'figures' ? 'is-active' : ''}`}
            onClick={() => onSelectTab('figures')}
          >
            <span>工艺与机理图解</span>
            <span className="qa-canvas-tab-count" data-testid="qa-canvas-count-figures">
              {figureCount}
            </span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'charts'}
            data-testid="qa-canvas-tab-charts"
            className={`qa-canvas-tab ${activeTab === 'charts' ? 'is-active' : ''}`}
            onClick={() => onSelectTab('charts')}
          >
            <span>定量指标对比</span>
            <span className="qa-canvas-tab-count" data-testid="qa-canvas-count-charts">
              {chartCount}
            </span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'citations'}
            data-testid="qa-canvas-tab-citations"
            className={`qa-canvas-tab ${activeTab === 'citations' ? 'is-active' : ''}`}
            onClick={() => onSelectTab('citations')}
          >
            <span>文献与外网证据</span>
            <span className="qa-canvas-tab-count" data-testid="qa-canvas-count-citations">
              {citationCount}
            </span>
          </button>
        </div>

        {boundTurnLabel && onResetToLatestTurn && (
          <button
            type="button"
            className="qa-turn-binding-reset"
            data-testid="btn-canvas-return-latest"
            onClick={onResetToLatestTurn}
          >
            {boundTurnLabel} · 切回最新一轮
          </button>
        )}
      </div>

      <div className="qa-canvas-body">
        {activeTab === 'figures' && (
          <div className="qa-canvas-stack" data-testid="qa-canvas-panel-figures">
            {figureCount > 0 ? (
              parsedRich.flowFigures.map((fig) =>
                fig.kind === 'qa-flow' ? (
                  <QaProcessFlowCard
                    key={fig.id}
                    spec={fig}
                    citations={activeCitations}
                    highlightedRef={highlightedRef}
                    getDomainDisplayName={getDomainDisplayName}
                    onHighlightRef={onHighlightRef}
                    onOpenLiterature={onOpenCitationLiterature}
                  />
                ) : (
                  <QaMermaidCard key={fig.id} spec={fig} />
                ),
              )
            ) : (
              <div className="qa-canvas-empty-card" data-testid="qa-canvas-empty-figures">
                <strong>
                  {isStreamingTurn
                    ? '正在根据文献证据组织工艺与机理结构…'
                    : '本轮回答未包含多步工艺或机理图解'}
                </strong>
                <p>
                  当提问涉及三步及以上制备工序衔接、设备条件流转或化学反应机理链时，此处自动渲染可点击检视的工序节点总图；简短概念问答请查看「文献与外网证据」标签页。
                </p>
              </div>
            )}
          </div>
        )}

        {activeTab === 'charts' && (
          <div className="qa-canvas-stack" data-testid="qa-canvas-panel-charts">
            {chartCount > 0 ? (
              <>
                {parsedRich.charts.map((ch) => (
                  <QaScientificChartCard
                    key={ch.id}
                    chart={ch}
                    citations={activeCitations}
                    highlightedRef={highlightedRef}
                    getDomainDisplayName={getDomainDisplayName}
                    onHighlightRef={onHighlightRef}
                    onOpenLiterature={onOpenCitationLiterature}
                  />
                ))}
                {parsedRich.tables.map((tbl) => (
                  <QaMirroredTableCard
                    key={tbl.id}
                    table={tbl}
                    citations={activeCitations}
                    highlightedRef={highlightedRef}
                    getDomainDisplayName={getDomainDisplayName}
                    onHighlightRef={onHighlightRef}
                    onOpenLiterature={onOpenCitationLiterature}
                  />
                ))}
              </>
            ) : (
              <div className="qa-canvas-empty-card" data-testid="qa-canvas-empty-charts">
                <strong>
                  {isStreamingTurn
                    ? '正在汇总文献中的定量实验与工况指标…'
                    : '本轮回答未包含多工况定量对比序列'}
                </strong>
                <p>
                  仅当馆藏论文、技术标准或外部学术文献存在真实的多温度梯度、多牌号或多倍率实验数据时才绘制对比曲线与数据矩阵，绝不虚构无出处数值。
                </p>
              </div>
            )}
          </div>
        )}

        <div
          className="qa-canvas-citations-host"
          hidden={activeTab !== 'citations'}
        >
          <ChatEvidenceSidebar
            activeCitations={activeCitations}
            hasAssistantTurn={hasAssistantTurn}
            highlightedRef={highlightedRef}
            selectedScopes={selectedScopes}
            domainId={domainId}
            getDomainDisplayName={getDomainDisplayName}
            onOpenCitationLiterature={onOpenCitationLiterature}
          />
        </div>
      </div>
    </aside>
  );
};
