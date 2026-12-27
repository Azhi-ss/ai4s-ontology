import React, { useMemo, useState } from 'react';
import {
  formatFileSizeShort,
  type ComposerAttachmentChip,
  type QaAttachmentItem,
} from '../../types/agentSession';
import {
  ATLAS_V1_MODULE_MAP,
  type AgentChatMessage,
  type AgentCitation,
  type AgentConfigStatus,
  type AgentScope,
  type AtlasModuleId,
  type DomainInfo,
  type PanoramaCoverageResponse,
  type QaModuleRedirectSpec,
} from '../../types/ontology';
import { AgentPillComposer } from '../common/AgentPillComposer';
import type { AtlasSelectOption } from '../common/AtlasSelect';
import { MarkdownAnswer } from '../MarkdownAnswer';
import { QaArchivalTraceBar } from './QaArchivalTraceBar';
import { QaModuleRedirectCard } from './QaModuleRedirectCard';
import { QaScopeSelectorPanel } from './QaScopeSelectorPanel';
import { formatLockedScopeBadge, isAtlasModuleId } from './qaScopeHelpers';
import type {
  ParsedAssistantRichAnswer,
  ResearchCanvasTabId,
} from './qaRichBlocksParser';

export interface ChatScopeGroup {
  domains: DomainInfo[];
  domainId: string;
  version: string;
  selectedScopes: AgentScope[];
  selectedModuleId: AtlasModuleId | '';
  panoramaCoverage: PanoramaCoverageResponse | null;
  versionChoiceByDomain: Record<string, string>;
  isLocked: boolean;
  scopeSyncError: string | null;
  getDomainDisplayName: (domainId: string) => string;
  onStartNewDraft: () => void;
  onToggleScopeDomain: (dom: DomainInfo) => void;
  onChangeScopeVersion: (dom: DomainInfo, nextVer: string) => void;
  onSelectModule: (moduleId: AtlasModuleId | '') => void;
}

export interface ChatComposerGroup {
  starterPrompts: string[];
  streaming: boolean;
  input: string;
  webSearchEnabled: boolean;
  attachments?: QaAttachmentItem[];
  uploadingAttachment?: boolean;
  uploadAttachmentError?: string | null;
  fileInputRef?: React.RefObject<HTMLInputElement>;
  agentConfig?: AgentConfigStatus | null;
  selectedModelValue?: string;
  modelOptions?: AtlasSelectOption[];
  modelSelectDisabled?: boolean;
  onSelectModel?: (val: string) => void;
  onUploadFiles?: (files: FileList) => void;
  onRemoveAttachment?: (attachmentId: string) => void;
  onDismissUploadError?: () => void;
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
  onRedirectToQa?: (spec: QaModuleRedirectSpec) => void;
  onRedirectToBuilder?: (spec: QaModuleRedirectSpec) => void;
  onViewModuleInPanorama?: (moduleId: AtlasModuleId) => void;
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
    selectedModuleId,
    panoramaCoverage,
    versionChoiceByDomain,
    isLocked,
    scopeSyncError,
    getDomainDisplayName,
    onStartNewDraft,
    onToggleScopeDomain,
    onChangeScopeVersion,
    onSelectModule,
  } = scope;
  const {
    starterPrompts,
    streaming,
    input,
    webSearchEnabled,
    attachments = [],
    uploadingAttachment = false,
    uploadAttachmentError = null,
    fileInputRef,
    agentConfig = null,
    selectedModelValue,
    modelOptions,
    modelSelectDisabled = false,
    onSelectModel,
    onUploadFiles,
    onRemoveAttachment,
    onDismissUploadError,
    messagesEndRef,
    onChangeInput,
    onToggleWebSearch,
    onSend,
    onStop,
  } = composer;
  const [dragActive, setDragActive] = useState(false);

  const composerAttachments = useMemo<ComposerAttachmentChip[]>(
    () =>
      attachments.map((att) => ({
        id: att.attachment_id,
        label: att.filename,
        format: att.format || 'FILE',
        metaText:
          att.block_count > 0
            ? `${att.block_count}段`
            : formatFileSizeShort(att.byte_size),
        unreadable: !att.readable,
        onRemove: onRemoveAttachment
          ? () => onRemoveAttachment(att.attachment_id)
          : undefined,
      })),
    [attachments, onRemoveAttachment],
  );
  const {
    onLocateInAtlas,
    onOpenCitationLiterature,
    onHighlightCitationRef,
    onOpenInlineLiterature,
    onSelectFigureAnchor,
    onBindTurnToCanvas,
    onRedirectToQa,
    onRedirectToBuilder,
    onViewModuleInPanorama,
  } = actions;

  const isEmptyWelcome = messages.length === 0 && !streaming;
  const assistantMessages = messages.filter((m) => m.role === 'assistant');
  const hasMultipleAssistantTurns = assistantMessages.length > 1;

  const lockedScopeBar = isLocked ? (
    <div
      className="qa-scope-locked-bar"
      data-testid="qa-scope-locked-bar"
      role="region"
      aria-label="已锁定知识库范围"
    >
      <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
        <span className="field-label">已锁定知识库：</span>
        {selectedScopes.map((sc) => {
          const scMod = sc.module_id && isAtlasModuleId(sc.module_id) ? sc.module_id : '';
          const modMeta = scMod ? ATLAS_V1_MODULE_MAP[scMod] : null;
          return (
            <span
              key={`${sc.domain_id}@${sc.version}#${scMod}`}
              className={`qa-locked-scope-badge ${
                modMeta?.domain === 'epistemic' ? 'is-epistemic' : ''
              }`}
              data-testid="qa-locked-scope-badge"
            >
              {formatLockedScopeBadge(getDomainDisplayName(sc.domain_id), scMod)}
              {sc.version ? ` · ${sc.version}` : ''}
            </span>
          );
        })}
      </div>
      <button
        type="button"
        data-testid="btn-new-chat-switch-scope"
        onClick={onStartNewDraft}
      >
        新建对话切换知识库
      </button>
    </div>
  ) : null;

  const composerForm = (
    <AgentPillComposer
      className={isEmptyWelcome ? 'is-home-composer' : 'is-reading-composer'}
      value={input}
      minRows={isEmptyWelcome ? 3 : 2}
      placeholder={
        isEmptyWelcome
          ? '输入领域工艺、机理或标准问题，或点击 + 上传文件查找内容…'
          : '继续追问，或点击 + 上传文件对照检索…'
      }
      ariaLabel="输入问答问题"
      inputTestId="agent-chat-input"
      sendTestId="btn-agent-send"
      stopTestId="btn-agent-stop"
      uploadTriggerTestId="btn-qa-upload-trigger"
      uploadInputTestId="qa-upload-input"
      modelSelectTestId="qa-model-select"
      busy={streaming}
      uploading={uploadingAttachment}
      sendDisabled={selectedScopes.length === 0}
      dragActive={dragActive}
      attachments={composerAttachments}
      agentConfig={agentConfig}
      selectedModelValue={selectedModelValue}
      modelOptions={modelOptions}
      modelSelectDisabled={modelSelectDisabled}
      onSelectModel={onSelectModel}
      fileInputRef={fileInputRef}
      topAccessory={
        uploadAttachmentError ? (
          <div className="banner banner-error" style={{ width: '100%' }}>
            <span>{uploadAttachmentError}</span>
            {onDismissUploadError && (
              <button type="button" onClick={onDismissUploadError}>
                关闭
              </button>
            )}
          </div>
        ) : undefined
      }
      leftAccessory={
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
          <span>{webSearchEnabled ? '联网补充' : '仅查馆藏'}</span>
        </button>
      }
      onChange={onChangeInput}
      onSubmit={() => onSend()}
      onStop={onStop}
      onUploadFiles={(files) => onUploadFiles?.(files)}
      onSetDragActive={setDragActive}
    />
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
              <QaScopeSelectorPanel
                domains={domains}
                selectedScopes={selectedScopes}
                selectedModuleId={selectedModuleId}
                versionChoiceByDomain={versionChoiceByDomain}
                panoramaCoverage={panoramaCoverage}
                streaming={streaming}
                scopeSyncError={scopeSyncError}
                onToggleScopeDomain={onToggleScopeDomain}
                onChangeScopeVersion={onChangeScopeVersion}
                onSelectModule={onSelectModule}
              />
            )}

            {lockedScopeBar}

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
          </div>
          <div ref={messagesEndRef} />
        </div>
        <div className="qa-home-composer-dock">{composerForm}</div>
      </div>
    );
  }

  return (
    <div
      className="chat-main-stream qa-reading-pane"
      data-testid="chat-main-stream"
      aria-label="沉浸阅读与追问流"
    >
      {lockedScopeBar}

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
            const hasRedirectBlock = Boolean(
              parsed?.proseBlocks.some(
                (blk) => blk.kind === 'module_redirect' || blk.kind === 'pending_redirect',
              ),
            );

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
                  hasAnswerProse={Boolean((msg.content || '').trim())}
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

                {msg.refused && !hasRedirectBlock && (
                  <div>
                    <span className="tag tag-warning">本地文献未覆盖说明</span>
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
                              onOpenCitationLiterature(cite, tab);
                            }}
                            onHighlightCitationRef={(refNum) =>
                              onHighlightCitationRef(refNum, msg.id)
                            }
                            onOpenLiterature={onOpenInlineLiterature}
                            onRedirectToQa={onRedirectToQa}
                            onRedirectToBuilder={onRedirectToBuilder}
                            onViewModuleInPanorama={onViewModuleInPanorama}
                          />
                        );
                      }

                      if (blk.kind === 'pending_redirect') {
                        return (
                          <div
                            key={blk.key}
                            className="qa-redirect-skeleton"
                            data-testid="qa-redirect-skeleton"
                            role="status"
                            aria-live="polite"
                          >
                            <span className="qa-skeleton-dot" aria-hidden="true" />
                            <span>{blk.label}</span>
                          </div>
                        );
                      }

                      if (blk.kind === 'module_redirect') {
                        return (
                          <QaModuleRedirectCard
                            key={blk.key}
                            spec={blk.spec}
                            webSearchEnabled={webSearchEnabled}
                            onRedirectToQa={onRedirectToQa}
                            onRedirectToBuilder={onRedirectToBuilder}
                            onViewModuleInPanorama={onViewModuleInPanorama}
                            onRetryExternalOnly={
                              webSearchEnabled
                                ? (spec) => onSend(`[仅检索外部参考资料] ${spec.question}`)
                                : undefined
                            }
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
