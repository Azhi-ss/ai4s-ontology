import React, { useRef, useState } from 'react';
import type {
  AgentChatMessage,
  AgentScope,
  DomainInfo,
} from '../../types/ontology';
import { MarkdownAnswer } from '../MarkdownAnswer';
import {
  getMatchingQaSlashCommands,
  isIncompleteQaSlashPrefix,
  parseQaSlashCommand,
  type QaSlashCommandItem,
} from './qaSlashCommands';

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
  importingFile: string | null;
  input: string;
  messagesEndRef: React.RefObject<HTMLDivElement>;
  onChangeInput: (val: string) => void;
  onSend: (overrideQuestion?: string) => void;
  onStop: () => void;
}

export interface ChatMessageActionsGroup {
  onImportDraft: (filename: string) => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onOpenInlineLiterature: (req: {
    domainId?: string;
    sourceId: string;
    location?: string;
  }) => void;
  onBridgeToBuilder?: (opts: {
    domainId: string;
    baselineVersion: string;
    prefillPrompt: string;
  }) => void;
}

interface ChatMessageStreamProps {
  messages: AgentChatMessage[];
  termNameByCode: Map<string, string>;
  scope: ChatScopeGroup;
  composer: ChatComposerGroup;
  actions: ChatMessageActionsGroup;
}

export const ChatMessageStream: React.FC<ChatMessageStreamProps> = ({
  messages,
  termNameByCode,
  scope,
  composer,
  actions,
}) => {
  const {
    domains,
    domainId,
    version,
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
    importingFile,
    input,
    messagesEndRef,
    onChangeInput,
    onSend,
    onStop,
  } = composer;
  const {
    onImportDraft,
    onLocateInAtlas,
    onOpenInlineLiterature,
    onBridgeToBuilder,
  } = actions;
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [slashIndex, setSlashIndex] = useState(0);
  const slashMatches = getMatchingQaSlashCommands(input);
  const slashSelection = parseQaSlashCommand(input);
  const slashNeedsArgument = Boolean(slashSelection && !slashSelection.argument);
  const showSlashMenu = !streaming && slashMatches.length > 0;

  const handleApplySlashCommand = (cmd: QaSlashCommandItem) => {
    const argument = input.replace(/^\s*\/[a-zA-Z]*\s*/, '');
    onChangeInput(argument ? `${cmd.command} ${argument}` : `${cmd.command} `);
    setSlashIndex(0);
    requestAnimationFrame(() => textareaRef.current?.focus());
  };

  const submitInput = () => {
    if (!slashSelection) {
      onSend();
      return;
    }
    if (!slashSelection.argument) return;
    onChangeInput('');
    onSend(slashSelection.command.buildQuestion(slashSelection.argument));
  };

  return (
    <div
      className="chat-main-stream"
      data-testid="chat-main-stream"
      aria-label="对话流"
    >
      {isLocked && (
        <div
          className="qa-scope-locked-bar"
          data-testid="qa-scope-locked-bar"
          role="region"
          aria-label="已锁定图谱范围"
        >
          <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
            <span className="field-label">已锁定图谱：</span>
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
            新建对话切换图谱
          </button>
        </div>
      )}

      <div className="chat-messages-scroll" data-testid="agent-message-list">
        {messages.length === 0 ? (
          <div className="stack-md">
            {!isLocked && (
              <div
                className="subtle-region qa-scope-selector"
                data-testid="qa-scope-selector"
                role="region"
                aria-label="本体图谱范围选择器"
              >
                <div className="qa-scope-header">
                  <div className="stack-sm qa-scope-heading">
                    <strong>选择问答图谱</strong>
                    <span className="meta-text">发送首问后锁定范围，回答附原文依据</span>
                  </div>
                  <button
                    type="button"
                    data-testid="qa-scope-select-all"
                    className={isAllSelected ? 'is-selected' : ''}
                    aria-pressed={isAllSelected}
                    disabled={streaming || domains.length === 0}
                    onClick={onToggleAllScopes}
                  >
                    全部已发布图谱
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
                    请至少选择一个本体图谱
                  </p>
                )}

                {scopeSyncError && (
                  <p className="meta-text" role="alert">
                    {scopeSyncError}
                  </p>
                )}
              </div>
            )}

            <div className="qa-welcome">
              <strong>从本体与原文中找答案</strong>
              <p className="meta-text prose-measure">
                可以直接提问，或从下面的问题开始。回答可定位到图谱概念，并在右侧核对引用原文。
              </p>
            </div>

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
        ) : (
          messages.map((msg, msgIdx) =>
            msg.role === 'user' ? (
              <div
                key={msg.id}
                className="agent-bubble-user"
                data-testid="agent-msg-user"
              >
                {msg.content}
              </div>
            ) : (
              <div
                key={msg.id}
                className="agent-bubble-assistant"
                data-testid="agent-msg-assistant"
              >
                {(msg.tools ?? []).length > 0 &&
                  (() => {
                    const toolsList = msg.tools ?? [];
                    const graphCount = toolsList.filter(
                      (t) => t.tool === 'ontology_graph',
                    ).length;
                    const bashCount = toolsList.length - graphCount;
                    const countLabel =
                      graphCount > 0 && bashCount > 0
                        ? `图谱工具 ${graphCount} 次 · 沙箱 bash ${bashCount} 次`
                        : graphCount > 0
                          ? `已执行 ${graphCount} 次图谱工具查询`
                          : `已执行 ${toolsList.length} 次沙箱 bash 查询`;
                    const latestDesc = [...toolsList]
                      .reverse()
                      .find((t) => Boolean(t.description))?.description;
                    return (
                      <details
                        className="agent-tool-trace"
                        data-testid="agent-tool-trace"
                      >
                        <summary>
                          <span className="wrap-anywhere">
                            {latestDesc
                              ? `工具调用轨迹（${countLabel}）：${latestDesc}`
                              : `工具调用轨迹：${countLabel}`}
                          </span>
                          {toolsList.some((t) => t.status === 'running') && (
                            <span className="tag">执行中</span>
                          )}
                        </summary>
                        <div
                          className="agent-tool-trace-list"
                          data-testid="agent-tool-trace-details"
                        >
                          {toolsList.map((t) => {
                            const isGraphTool = t.tool === 'ontology_graph';
                            const cmdDisplay = isGraphTool
                              ? t.command
                              : `$ ${t.command}`;
                            return (
                              <div key={t.id} className="agent-tool-step">
                                <div
                                  className="row-wrap"
                                  style={{ justifyContent: 'space-between' }}
                                >
                                  <div
                                    className="stack-sm"
                                    style={{ minWidth: 0, flex: '1 1 240px' }}
                                  >
                                    {t.description ? (
                                      <>
                                        <strong className="wrap-anywhere">
                                          {t.description}
                                        </strong>
                                        <code className="meta-text wrap-anywhere">
                                          {cmdDisplay}
                                        </code>
                                      </>
                                    ) : (
                                      <code
                                        className="wrap-anywhere"
                                        style={{ fontWeight: 600 }}
                                      >
                                        {cmdDisplay}
                                      </code>
                                    )}
                                  </div>
                                  <div className="row-wrap">
                                    {isGraphTool && (
                                      <span className="tag">图谱工具</span>
                                    )}
                                    <span
                                      className={`tag ${
                                        t.status === 'running'
                                          ? ''
                                          : t.exit_code === 0
                                            ? 'tag-success'
                                            : 'tag-error'
                                      }`}
                                    >
                                      {t.status === 'running'
                                        ? '运行中'
                                        : `exit ${t.exit_code ?? 0}`}
                                    </span>
                                    {t.duration_ms !== undefined && (
                                      <span className="meta-text">
                                        {t.duration_ms}ms
                                      </span>
                                    )}
                                  </div>
                                </div>
                                {t.output && (
                                  <pre className="bash-output-pre">{t.output}</pre>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </details>
                    );
                  })()}

                {msg.refused && (
                  <div>
                    <span className="tag tag-warning">严格有据拒答</span>
                  </div>
                )}

                <div className="agent-answer-body" data-testid="agent-answer-body">
                  {msg.content ? (
                    <MarkdownAnswer
                      content={msg.content}
                      citations={msg.citations ?? []}
                      termNameByCode={termNameByCode}
                      onLocateInAtlas={onLocateInAtlas}
                      onOpenLiterature={onOpenInlineLiterature}
                    />
                  ) : msg.streaming ? (
                    <span className="meta-text">
                      正在沙箱内检索已选本体图谱并推演有据结论…
                    </span>
                  ) : null}
                </div>

                {msg.draft_files && msg.draft_files.length > 0 && (
                  <div className="row-wrap">
                    {msg.draft_files.map((fname) => (
                      <button
                        key={fname}
                        type="button"
                        data-testid="btn-import-session-draft"
                        disabled={importingFile === fname}
                        onClick={() => onImportDraft(fname)}
                      >
                        {importingFile === fname
                          ? `正在导入 ${fname}…`
                          : `将 ${fname} 导入为草稿`}
                      </button>
                    ))}
                  </div>
                )}

                {msg.error && (
                  <div className="banner banner-error">
                    <span>{msg.error}</span>
                  </div>
                )}

                <div className="agent-answer-footer">
                  {msg.metrics ? (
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
                      {(msg.metrics.graph_calls ?? 0) > 0 && (
                        <>
                          <span>·</span>
                          <span>图谱 {msg.metrics.graph_calls} 次</span>
                        </>
                      )}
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
                  ) : (
                    <span />
                  )}

                  {!msg.streaming && msg.content && onBridgeToBuilder && (
                    <button
                      type="button"
                      className="btn-ghost btn-compact"
                      data-testid="btn-bridge-to-builder"
                      onClick={() => {
                        const primary = selectedScopes[0];
                        const targetDid = primary?.domain_id || domainId;
                        const targetVer = primary?.version || version;
                        let prevUserQuestion = '';
                        for (let k = msgIdx - 1; k >= 0; k -= 1) {
                          if (messages[k]?.role === 'user') {
                            prevUserQuestion = messages[k].content;
                            break;
                          }
                        }
                        const excerpt = msg.content.replace(/\s+/g, ' ').slice(0, 140);
                        const prefill = prevUserQuestion
                          ? `针对知识问答发现的本体缺口进行增量补全：原问题「${prevUserQuestion.slice(0, 80)}」（问答摘要：${excerpt}…），请检索开放获取文献并补充缺失的通用概念与关系约束。`
                          : `补充该领域当前缺失的通用本体概念与文献证据（参考问答上下文：${excerpt}…）`;
                        onBridgeToBuilder({
                          domainId: targetDid,
                          baselineVersion: targetVer,
                          prefillPrompt: prefill,
                        });
                      }}
                    >
                      去建本体智能体补全此缺口
                    </button>
                  )}
                </div>
              </div>
            ),
          )
        )}
        <div ref={messagesEndRef} />
      </div>

      <form
        className="chat-composer-form"
        onSubmit={(e) => {
          e.preventDefault();
          submitInput();
        }}
      >
        {showSlashMenu && (
          <div
            className="builder-slash-menu qa-slash-menu"
            data-testid="qa-slash-menu"
            role="listbox"
            aria-label="问答快捷命令"
          >
            {slashMatches.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                role="option"
                aria-selected={idx === slashIndex % slashMatches.length}
                data-testid={`qa-slash-option-${item.id}`}
                className={`builder-slash-menu-item ${idx === slashIndex % slashMatches.length ? 'is-highlighted' : ''}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  handleApplySlashCommand(item);
                }}
              >
                <span className="code-id builder-slash-cmd-token">{item.command}</span>
                <span>{item.shortLabel}</span>
                <span className="builder-slash-cmd-desc">{item.description}</span>
              </button>
            ))}
          </div>
        )}
        <div className="chat-composer-box">
          <textarea
            ref={textareaRef}
            data-testid="agent-chat-input"
            rows={3}
            value={input}
            onChange={(e) => {
              onChangeInput(e.target.value);
              setSlashIndex(0);
            }}
            onKeyDown={(e) => {
              if (showSlashMenu) {
                if (e.key === 'ArrowDown') {
                  e.preventDefault();
                  setSlashIndex((prev) => (prev + 1) % slashMatches.length);
                  return;
                }
                if (e.key === 'ArrowUp') {
                  e.preventDefault();
                  setSlashIndex((prev) => (prev - 1 + slashMatches.length) % slashMatches.length);
                  return;
                }
                if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey && isIncompleteQaSlashPrefix(input))) {
                  e.preventDefault();
                  handleApplySlashCommand(slashMatches[slashIndex % slashMatches.length]);
                  return;
                }
              }
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                submitInput();
              }
            }}
            placeholder="输入问题，或输入 / 使用快捷命令…"
            aria-label="输入问答问题"
          />
          <div className="chat-composer-footer">
            <span className="meta-text chat-composer-note">
              {selectedScopes.length === 0
                ? '请至少选择一个本体图谱后再发送提问'
                : slashNeedsArgument
                  ? `请输入：${slashSelection!.command.placeholderArg}`
                  : slashMatches.length > 0
                    ? '选择快捷命令，或继续输入筛选'
                    : '/ 快捷命令 · Enter 发送 · Shift+Enter 换行'}
            </span>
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
                disabled={
                  streaming ||
                  !input.trim() ||
                  selectedScopes.length === 0 ||
                  slashMatches.length > 0 ||
                  slashNeedsArgument
                }
              >
                {streaming ? '回答中…' : '发送'}
              </button>
            </div>
          </div>
        </div>
      </form>
    </div>
  );
};
