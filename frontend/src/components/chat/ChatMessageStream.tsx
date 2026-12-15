import React from 'react';
import type {
  AgentChatMessage,
  AgentCitation,
  AgentScope,
  DomainInfo,
} from '../../types/ontology';
import { MarkdownAnswer } from '../MarkdownAnswer';
import { QaArchivalTraceBar } from './QaArchivalTraceBar';
import type {
  ParsedAssistantRichAnswer,
  ResearchCanvasTabId,
} from './qaRichBlocksParser';

export interface ChatScopeGroup {
  domains: DomainInfo[];
  domainId: string;
  version: string;
  selectedScopes: AgentScope[];
  versionChoiceByDomain: Record<string, string>;
  isLocked: boolean;
  isAllSelected: boolean;
  scopeSyncError: string | null;
  getDomainDisplayName: (domainId: string) => string;
  onStartNewDraft: () => void;
  onToggleAllScopes: () => void;
  onToggleScopeDomain: (dom: DomainInfo) => void;
  onChangeScopeVersion: (dom: DomainInfo, nextVer: string) => void;
}

export interface ChatComposerGroup {
  starterPrompts: string[];
  streaming: boolean;
  input: string;
  webSearchEnabled: boolean;
  messagesEndRef: React.RefObject<HTMLDivElement>;
  onChangeInput: (val: string) => void;
  onToggleWebSearch: () => void;
  onSend: (overrideQuestion?: string) => void;
  onStop: () => void;
}

export interface ChatMessageActionsGroup {
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onOpenCitationLiterature: (cite: AgentCitation, initialTab: 'text' | 'pdf') => void;
  onHighlightCitationRef: (refNum: number, messageId?: string) => void;
  onOpenInlineLiterature: (req: {
    domainId?: string;
    sourceId: string;
    location?: string;
  }) => void;
  onSelectFigureAnchor: (
    messageId: string,
    targetTab: ResearchCanvasTabId,
    figureId: string,
  ) => void;
  onBindTurnToCanvas: (messageId: string) => void;
}

interface ChatMessageStreamProps {
  messages: AgentChatMessage[];
  parsedByMsgId: Map<string, ParsedAssistantRichAnswer>;
  activeCanvasMsgId: string | null;
  activeCanvasTab: ResearchCanvasTabId;
  focusedFigureId: string | null;
  highlightedRef: number | null;
  termNameByCode: Map<string, string>;
  scope: ChatScopeGroup;
  composer: ChatComposerGroup;
  actions: ChatMessageActionsGroup;
}

export const ChatMessageStream: React.FC<ChatMessageStreamProps> = ({
  messages,
  parsedByMsgId,
  activeCanvasMsgId,
  activeCanvasTab,
  focusedFigureId,
  highlightedRef,
  termNameByCode,
  scope,
  composer,
  actions,
}) => {
  const {
    domains,
    selectedScopes,
    versionChoiceByDomain,
    isLocked,
    isAllSelected,
    scopeSyncError,
    getDomainDisplayName,
    onStartNewDraft,
    onToggleAllScopes,
    onToggleScopeDomain,
    onChangeScopeVersion,
  } = scope;
  const {
    starterPrompts,
    streaming,
    input,
    webSearchEnabled,
    messagesEndRef,
    onChangeInput,
    onToggleWebSearch,
    onSend,
    onStop,
  } = composer;
  const {
    onLocateInAtlas,
    onOpenCitationLiterature,
    onHighlightCitationRef,
    onOpenInlineLiterature,
    onSelectFigureAnchor,
    onBindTurnToCanvas,
  } = actions;

  const isEmptyWelcome = messages.length === 0 && !streaming;
  const assistantMessages = messages.filter((m) => m.role === 'assistant');
  const hasMultipleAssistantTurns = assistantMessages.length > 1;

  const composerForm = (
    <form
      className={`chat-composer-form ${isEmptyWelcome ? 'is-home-composer' : 'is-reading-composer'}`}
      onSubmit={(e) => {
        e.preventDefault();
        onSend();
      }}
    >
      <div className="chat-composer-box">
        <textarea
          data-testid="agent-chat-input"
          rows={isEmptyWelcome ? 3 : 2}
          value={input}
          onChange={(e) => onChangeInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              onSend();
            }
          }}
          placeholder={
            isEmptyWelcome
              ? '输入领域工艺流程、材料机理、设备条件或技术标准问题…'
              : '在左侧阅读流继续追问，右侧科研画板同步呈现本轮图解、指标曲线与文献证据…'
          }
          aria-label="输入问答问题"
        />
        <div className="chat-composer-footer">
          <div className="row-wrap chat-composer-controls">
            <button
              type="button"
              className={`qa-web-search-pill ${webSearchEnabled ? 'is-enabled' : ''}`}
              data-testid="qa-web-search-toggle"
              aria-pressed={webSearchEnabled}
              disabled={streaming}
              onClick={onToggleWebSearch}
              title={
                webSearchEnabled
                  ? '馆藏优先；馆藏未覆盖处自动检索开放学术文献与技术网页'
                  : '严格离线仅查馆藏文献，不发起任何外部检索'
              }
            >
              <span className="qa-web-search-dot" aria-hidden="true" />
              <span>{webSearchEnabled ? '联网补充：开' : '联网补充：关'}</span>
            </button>
            <span className="meta-text chat-composer-note">
              {selectedScopes.length === 0
                ? '请至少选择一个领域知识库后再提问'
                : webSearchEnabled
                  ? '馆藏优先 · 未覆盖处联网检索补充 · Enter 发送'
                  : '仅查当前馆藏文献（100% 离线） · Enter 发送'}
            </span>
          </div>
          <div className="chat-composer-actions">
            {streaming && (
              <button
                type="button"
                className="btn-danger"
                data-testid="btn-agent-stop"
                onClick={onStop}
              >
                停止生成
              </button>
            )}
            <button
              type="submit"
              className="btn-primary"
              data-testid="btn-agent-send"
              disabled={streaming || !input.trim() || selectedScopes.length === 0}
            >
              {streaming ? '回答中…' : isEmptyWelcome ? '发送' : '追问'}
            </button>
          </div>
        </div>
      </div>
    </form>
  );

  if (isEmptyWelcome) {
    return (
      <div
        className="chat-main-stream qa-home-pane"
        data-testid="chat-main-stream"
        aria-label="领域知识问答首屏"
      >
        <div className="qa-home-scroll" data-testid="agent-message-list">
          <div className="qa-home-stage">
            <div className="qa-welcome">
              <span className="qa-home-eyebrow">SPLIT RESEARCH CANVAS · DOMAIN KNOWLEDGE Q&amp;A</span>
              <h3 className="qa-home-title">领域工艺、机理与标准知识问答</h3>
              <p className="qa-home-desc">
                直接提问制备工艺衔接、化学与相变机理、核心设备参数及检验指标。进入对话后自动展开「左文沉浸阅读 ＋ 右侧图解与证据大画板」双舞台工作区。
              </p>
            </div>

            {!isLocked && (
              <div
                className="subtle-region qa-scope-selector"
                data-testid="qa-scope-selector"
                role="region"
                aria-label="领域知识库范围选择器"
              >
                <div className="qa-scope-header">
                  <div className="stack-sm qa-scope-heading">
                    <strong>选择领域知识库范围</strong>
                    <span className="meta-text">
                      发送首问后锁定领域范围，回答附馆藏文献或联网检索出处
                    </span>
                  </div>
                  <button
                    type="button"
                    data-testid="qa-scope-select-all"
                    className={isAllSelected ? 'is-selected' : ''}
                    aria-pressed={isAllSelected}
                    disabled={streaming || domains.length === 0}
                    onClick={onToggleAllScopes}
                  >
                    全部领域知识库
                  </button>
                </div>

                <div className="qa-scope-options">
                  {domains.map((dom) => {
                    const activeSc = selectedScopes.find((s) => s.domain_id === dom.id);
                    const checked = Boolean(activeSc);
                    const versions =
                      dom.release_versions.length > 0
                        ? dom.release_versions
                        : [dom.head_version];
                    const chosenVersion =
                      activeSc?.version ||
                      versionChoiceByDomain[dom.id] ||
                      dom.head_version;
                    return (
                      <div
                        key={dom.id}
                        className={`qa-scope-option-row ${checked ? 'is-selected' : ''}`}
                      >
                        <button
                          type="button"
                          className={`qa-scope-pill ${checked ? 'is-selected' : ''}`}
                          data-testid={`qa-scope-option-${dom.id}`}
                          aria-pressed={checked}
                          disabled={streaming}
                          onClick={() => onToggleScopeDomain(dom)}
                        >
                          <span className="qa-scope-check" aria-hidden="true">
                            {checked ? '✓' : ''}
                          </span>
                          <span className="wrap-anywhere">{dom.display_name}</span>
                        </button>
                        <select
                          className="qa-scope-version-select"
                          data-testid={`qa-scope-version-${dom.id}`}
                          aria-label={`${dom.display_name} 版本`}
                          value={chosenVersion}
                          disabled={streaming}
                          onChange={(e) => onChangeScopeVersion(dom, e.target.value)}
                        >
                          {versions.map((ver) => (
                            <option key={ver} value={ver}>
                              {ver}
                            </option>
                          ))}
                        </select>
                      </div>
                    );
                  })}
                </div>

                {selectedScopes.length === 0 && (
                  <p
                    className="qa-scope-empty-hint"
                    data-testid="qa-scope-empty-hint"
                    role="status"
                  >
                    请至少选择一个领域知识库
                  </p>
                )}

                {scopeSyncError && (
                  <p className="meta-text" role="alert">
                    {scopeSyncError}
                  </p>
                )}
              </div>
            )}

            {isLocked && (
              <div
                className="qa-scope-locked-bar"
                data-testid="qa-scope-locked-bar"
                role="region"
                aria-label="已锁定知识库范围"
              >
                <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
                  <span className="field-label">已锁定知识库：</span>
                  {selectedScopes.map((sc) => (
                    <span
                      key={`${sc.domain_id}@${sc.version}`}
                      className="tag tag-selected"
                    >
                      {getDomainDisplayName(sc.domain_id)} · {sc.version}
                    </span>
                  ))}
                </div>
                <button
                  type="button"
                  data-testid="btn-new-chat-switch-scope"
                  onClick={onStartNewDraft}
                  disabled={streaming}
                >
                  新建对话切换知识库
                </button>
              </div>
            )}

            <div className="chat-starter-grid">
              {starterPrompts.map((promptText, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="agent-starter-btn"
                  data-testid="agent-starter-prompt"
                  disabled={streaming || selectedScopes.length === 0}
                  onClick={() => onSend(promptText)}
                >
                  {promptText}
                </button>
              ))}
            </div>

            {composerForm}
          </div>
          <div ref={messagesEndRef} />
        </div>
      </div>
    );
  }

  return (
    <div
      className="chat-main-stream qa-reading-pane"
      data-testid="chat-main-stream"
      aria-label="沉浸阅读与追问流"
    >
      {isLocked && (
        <div
          className="qa-scope-locked-bar"
          data-testid="qa-scope-locked-bar"
          role="region"
          aria-label="已锁定知识库范围"
        >
          <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
            <span className="field-label">已锁定知识库：</span>
            {selectedScopes.map((sc) => (
              <span
                key={`${sc.domain_id}@${sc.version}`}
                className="tag tag-selected"
              >
                {getDomainDisplayName(sc.domain_id)} · {sc.version}
              </span>
            ))}
          </div>
          <button
            type="button"
            data-testid="btn-new-chat-switch-scope"
            onClick={onStartNewDraft}
            disabled={streaming}
          >
            新建对话切换知识库
          </button>
        </div>
      )}

      <div className="qa-reading-scroll" data-testid="agent-message-list">
        <div className="qa-prose-measure">
          {messages.map((msg) => {
            if (msg.role === 'user') {
              return (
                <div key={msg.id} className="qa-user-row">
                  <div
                    className="agent-bubble-user"
                    data-testid="agent-msg-user"
                  >
                    {msg.content}
                  </div>
                </div>
              );
            }

            const parsed = parsedByMsgId.get(msg.id);
            const isTurnBound = msg.id === activeCanvasMsgId;
            const turnIdx = assistantMessages.findIndex((m) => m.id === msg.id) + 1;

            return (
              <div
                key={msg.id}
                className={`agent-bubble-assistant ${isTurnBound ? 'is-canvas-bound' : ''}`}
                data-testid="agent-msg-assistant"
              >
                <QaArchivalTraceBar
                  tools={msg.tools}
                  traceSteps={msg.trace_steps}
                  citations={msg.citations}
                  metrics={msg.metrics}
                  streaming={msg.streaming}
                />

                {hasMultipleAssistantTurns && (
                  <div className="qa-turn-bind-row">
                    <span className="qa-turn-seq-label">第 {turnIdx} 轮回答</span>
                    {isTurnBound ? (
                      <span
                        className="qa-turn-bound-badge"
                        data-testid="qa-turn-bound-active"
                      >
                        ● 右侧画板当前绑定本轮
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="qa-turn-bind-btn"
                        data-testid="btn-bind-turn-canvas"
                        onClick={() => onBindTurnToCanvas(msg.id)}
                      >
                        在画板查看本轮图解与证据
                      </button>
                    )}
                  </div>
                )}

                {msg.refused && (
                  <div>
                    <span className="tag tag-warning">馆藏未覆盖说明</span>
                  </div>
                )}

                <div className="agent-answer-body" data-testid="agent-answer-body">
                  {parsed && parsed.proseBlocks.length > 0 ? (
                    parsed.proseBlocks.map((blk) => {
                      if (blk.kind === 'markdown') {
                        return (
                          <MarkdownAnswer
                            key={blk.key}
                            content={blk.markdown}
                            citations={msg.citations ?? []}
                            termNameByCode={termNameByCode}
                            highlightedRef={isTurnBound ? highlightedRef : null}
                            getDomainDisplayName={getDomainDisplayName}
                            onLocateInAtlas={onLocateInAtlas}
                            onOpenCitationLiterature={(cite, tab) => {
                              onBindTurnToCanvas(msg.id);
                              onOpenCitationLiterature(cite, tab);
                            }}
                            onHighlightCitationRef={(refNum) =>
                              onHighlightCitationRef(refNum, msg.id)
                            }
                            onOpenLiterature={onOpenInlineLiterature}
                          />
                        );
                      }

                      if (blk.kind === 'pending_figure') {
                        return (
                          <div
                            key={blk.key}
                            className="qa-figure-skeleton"
                            data-testid={`qa-figure-skeleton-${blk.figureKind}`}
                            role="status"
                            aria-live="polite"
                          >
                            <span className="qa-skeleton-dot" aria-hidden="true" />
                            <span>{blk.label}</span>
                          </div>
                        );
                      }

                      const isAnchorActive =
                        isTurnBound &&
                        activeCanvasTab === blk.targetTab &&
                        (focusedFigureId === null || focusedFigureId === blk.figureId);

                      return (
                        <button
                          key={blk.key}
                          type="button"
                          className={`qa-anchor-card ${isAnchorActive ? 'is-active' : ''}`}
                          data-testid="qa-figure-anchor-card"
                          data-target-tab={blk.targetTab}
                          onClick={() =>
                            onSelectFigureAnchor(msg.id, blk.targetTab, blk.figureId)
                          }
                        >
                          <span className="qa-anchor-top">
                            <span className="qa-anchor-badge">[{blk.badgeText}]</span>
                            <span className="qa-anchor-status">
                              {isAnchorActive ? '右画板展示中' : '点击投射至右画板'}
                            </span>
                          </span>
                          <strong className="qa-anchor-title">{blk.title}</strong>
                          <span className="qa-anchor-desc">{blk.summary}</span>
                        </button>
                      );
                    })
                  ) : msg.streaming ? (
                    <span className="meta-text">
                      正在检索领域馆藏文献并整理专业回答…
                    </span>
                  ) : null}
                </div>

                {msg.error && (
                  <div className="banner banner-error">
                    <span>{msg.error}</span>
                  </div>
                )}

                {msg.metrics && (
                  <div className="agent-answer-footer">
                    <div
                      className="agent-metrics-bar"
                      data-testid="agent-turn-metrics"
                    >
                      <span>
                        tokens {msg.metrics.tokens_in} / {msg.metrics.tokens_out}
                      </span>
                      <span>·</span>
                      <span>上下文占用 {msg.metrics.context_used_pct}%</span>
                      <span>·</span>
                      <span>耗时 {msg.metrics.elapsed_sec}s</span>
                      <span>·</span>
                      <span>bash {msg.metrics.bash_calls} 次</span>
                      {msg.metrics.estimated_cost_usd !== null &&
                        msg.metrics.estimated_cost_usd !== undefined && (
                          <>
                            <span>·</span>
                            <span>
                              估算 ${msg.metrics.estimated_cost_usd.toFixed(4)}
                            </span>
                          </>
                        )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
          <div ref={messagesEndRef} />
        </div>
      </div>

      {composerForm}
    </div>
  );
};
