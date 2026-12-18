import React, { useRef, useState } from 'react';
import type {
  DomainInfo,
  ExtractionJobMetrics,
  ExtractionMode,
  ExtractionSessionCandidatePaper,
  ExtractionSessionDetail,
  ExtractionSessionPrivateDraft,
} from '../../types/ontology';
import { MarkdownAnswer } from '../MarkdownAnswer';
import {
  BuilderSlashCommandBar,
  type BuilderSlashCommandItem,
  getMatchingSlashCommands,
  isIncompleteSlashPrefix,
} from './BuilderSlashCommandBar';

export interface BuilderTargetConfigGroup {
  domains: DomainInfo[];
  selectedDomainInfo: DomainInfo | null;
  isTargetLocked: boolean;
  draftMode: ExtractionMode;
  draftDomainId: string;
  draftBaselineVersion: string;
  draftColdDomainName: string;
  onStartNewSessionDraft: () => void;
  onChangeDraftMode: (mode: ExtractionMode) => void;
  onChangeDraftDomain: (domainId: string) => void;
  onChangeDraftBaselineVersion: (ver: string) => void;
  onChangeDraftColdDomainName: (name: string) => void;
}

export interface BuilderTurnStatusGroup {
  activeSession: ExtractionSessionDetail | null;
  privateDraft: ExtractionSessionPrivateDraft | null;
  latestSelectionMsgId: string | null;
  selectedCandidateCount: number;
  primarySlot: 'confirm_papers' | 'submit_draft' | 'send';
  runningTurn: boolean;
  liveStageLabel: string;
  liveLogs: string[];
  liveMetrics: ExtractionJobMetrics | null;
}

export interface BuilderComposerGroup {
  starterPrompts: string[];
  uploadingFile: boolean;
  dragActive: boolean;
  input: string;
  fileInputRef: React.RefObject<HTMLInputElement>;
  messagesEndRef: React.RefObject<HTMLDivElement>;
  onUploadFiles: (files: FileList) => void;
  onSetDragActive: (active: boolean) => void;
  onChangeInput: (val: string) => void;
}

export interface BuilderStreamActionsGroup {
  onToggleCandidatePaper: (candidateId: string, checked: boolean) => void;
  onExecuteTurn: (opts: {
    text: string;
    action?: 'auto' | 'search_only' | 'start_extraction' | 'refine';
  }) => void;
  onStopTurn?: () => void;
  onOpenMaterialsTab: () => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
}

interface BuilderMessageStreamProps {
  target: BuilderTargetConfigGroup;
  turn: BuilderTurnStatusGroup;
  composer: BuilderComposerGroup;
  actions: BuilderStreamActionsGroup;
}

export const BuilderMessageStream: React.FC<BuilderMessageStreamProps> = ({
  target,
  turn,
  composer,
  actions,
}) => {
  const {
    domains,
    selectedDomainInfo,
    isTargetLocked,
    draftMode,
    draftDomainId,
    draftBaselineVersion,
    draftColdDomainName,
    onStartNewSessionDraft,
    onChangeDraftMode,
    onChangeDraftDomain,
    onChangeDraftBaselineVersion,
    onChangeDraftColdDomainName,
  } = target;
  const {
    activeSession,
    privateDraft,
    latestSelectionMsgId,
    selectedCandidateCount,
    primarySlot,
    runningTurn,
    liveStageLabel,
    liveLogs,
    liveMetrics,
  } = turn;
  const {
    starterPrompts,
    uploadingFile,
    dragActive,
    input,
    fileInputRef,
    messagesEndRef,
    onUploadFiles,
    onSetDragActive,
    onChangeInput,
  } = composer;
  const {
    onToggleCandidatePaper,
    onExecuteTurn,
    onStopTurn,
    onOpenMaterialsTab,
    onLocateInAtlas,
  } = actions;

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [slashIndex, setSlashIndex] = useState(0);

  const handleApplySlashCommand = (cmd: BuilderSlashCommandItem) => {
    const stripped = input.replace(/^\s*\/[a-zA-Z]*\s*/, '');
    const nextVal = stripped ? `${cmd.command} ${stripped}` : `${cmd.command} `;
    onChangeInput(nextVal);
    setSlashIndex(0);
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
    });
  };

  return (
    <div
      className="chat-main-stream"
      data-testid="builder-chat-main"
      aria-label="建本体对话主区"
    >
      {isTargetLocked && activeSession ? (
        <div
          className="qa-scope-locked-bar"
          data-testid="builder-target-locked-bar"
          role="region"
          aria-label="已锁定建模目标"
        >
          <div className="row-wrap" style={{ minWidth: 0, flex: '1 1 auto' }}>
            <span className="field-label">已锁定目标：</span>
            <span className="tag tag-selected">
              {activeSession.mode === 'cold_start'
                ? `从零建新领域 · ${activeSession.domain_name || activeSession.domain_id} (V0.1 冷启动)`
                : `已有领域增量 · ${activeSession.domain_name || activeSession.domain_id} @ ${activeSession.baseline_version}`}
            </span>
          </div>
          <button
            type="button"
            data-testid="btn-builder-switch-target-new"
            onClick={onStartNewSessionDraft}
          >
            新建会话切换目标
          </button>
        </div>
      ) : (
        <div
          className="builder-target-picker"
          data-testid="builder-target-picker"
          role="region"
          aria-label="选择建模目标"
        >
          <div className="row-wrap" style={{ flex: '1 1 auto' }}>
            <span className="field-label">建模目标：</span>
            <button
              type="button"
              data-testid="builder-mode-incremental"
              className={`builder-target-pill ${
                draftMode === 'incremental' ? 'is-selected' : ''
              }`}
              aria-pressed={draftMode === 'incremental'}
              disabled={runningTurn || domains.length === 0}
              onClick={() => onChangeDraftMode('incremental')}
            >
              已有领域增量
            </button>
            <button
              type="button"
              data-testid="builder-mode-cold-start"
              className={`builder-target-pill ${
                draftMode === 'cold_start' ? 'is-selected' : ''
              }`}
              aria-pressed={draftMode === 'cold_start'}
              disabled={runningTurn}
              onClick={() => onChangeDraftMode('cold_start')}
            >
              从零建新领域
            </button>

            {draftMode === 'incremental' ? (
              <>
                <select
                  aria-label="增量目标领域"
                  data-testid="builder-target-domain-select"
                  className="header-select"
                  value={draftDomainId}
                  disabled={runningTurn}
                  onChange={(e) => onChangeDraftDomain(e.target.value)}
                >
                  {domains.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.display_name}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="锁定基线版本"
                  data-testid="builder-target-version-select"
                  className="header-select"
                  value={draftBaselineVersion}
                  disabled={runningTurn}
                  onChange={(e) => onChangeDraftBaselineVersion(e.target.value)}
                >
                  {(selectedDomainInfo?.release_versions?.length
                    ? selectedDomainInfo.release_versions
                    : [draftBaselineVersion]
                  ).map((ver) => (
                    <option key={ver} value={ver}>
                      基线 {ver}
                    </option>
                  ))}
                </select>
              </>
            ) : (
              <input
                type="text"
                aria-label="目标新领域名称"
                data-testid="builder-cold-domain-name-input"
                className="builder-cold-input"
                value={draftColdDomainName}
                disabled={runningTurn}
                onChange={(e) => onChangeDraftColdDomainName(e.target.value)}
                placeholder="可选填新领域名（如：镁合金），留空由首句自动归纳"
              />
            )}
          </div>
          <span className="meta-text">发送首句后锁定</span>
        </div>
      )}

      <div className="chat-messages-scroll" data-testid="builder-message-list">
        {!activeSession || (activeSession.messages?.length ?? 0) === 0 ? (
          <div className="stack-md">
            <div className="subtle-region stack-sm">
              <strong>对话式建本体（选文确认 · 只读探讨 · 按令改稿）</strong>
              <p className="meta-text prose-measure">
                1. 输入建模议题（或用 <code className="code-id">/search</code>）检索四源开放学术文献，也可直接上传本地 PDF/XML；默认先返回候选文献卡供勾选确认；
                <br />
                2. 勾选确认后点击「确认选文并开始建本体」（或输入 <code className="code-id">/build</code>），在受控沙箱内读取全文、构建草稿并通过确定性结构与逐字引句校验；
                <br />
                3. 已有草稿后普通对话默认为<strong>只读探讨</strong>（核查依据、商讨方案而不误改草稿）；回复确认或用 <code className="code-id">/refine</code> 才落刀修改，满意后点右侧「提交为待审草稿」。
              </p>
            </div>

            <div className="chat-starter-grid">
              {starterPrompts.map((pText, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="agent-starter-btn"
                  data-testid="builder-starter-prompt"
                  disabled={runningTurn}
                  onClick={() => onExecuteTurn({ text: pText })}
                >
                  {pText}
                </button>
              ))}
            </div>
          </div>
        ) : (
          (activeSession.messages ?? []).map((msg) => {
            if (msg.role === 'user') {
              return (
                <div
                  key={msg.message_id}
                  className="agent-bubble-user"
                  data-testid="builder-msg-user"
                >
                  {msg.content}
                </div>
              );
            }

            const isInteractiveSelection =
              msg.turn_kind === 'paper_selection' &&
              msg.message_id === latestSelectionMsgId &&
              activeSession.status !== 'submitted';

            const cardsToRender: ExtractionSessionCandidatePaper[] = isInteractiveSelection
              ? activeSession.candidate_papers ?? []
              : msg.candidate_papers ?? [];

            return (
              <div
                key={msg.message_id}
                className="agent-bubble-assistant"
                data-testid="builder-msg-assistant"
              >
                <div className="agent-answer-body" data-testid="builder-answer-body">
                  <MarkdownAnswer
                    content={msg.content}
                    citations={[]}
                    termNameByCode={new Map()}
                    onLocateInAtlas={onLocateInAtlas}
                  />
                </div>

                {cardsToRender.length > 0 && (
                  <div
                    className="builder-candidate-cards stack-sm"
                    data-testid="builder-candidate-cards"
                  >
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <span className="field-label">
                        候选文献清单（共 {cardsToRender.length} 篇
                        {isInteractiveSelection
                          ? ` · 已选 ${selectedCandidateCount} 篇`
                          : ''}
                        ）
                      </span>
                      {isInteractiveSelection && (
                        <span className="meta-text">
                          优先勾选含 JATS XML 或白名单 OA PDF 的文献
                        </span>
                      )}
                    </div>

                    {cardsToRender.map((cand, cIdx) => {
                      const checked = Boolean(cand.selected);
                      return (
                        <label
                          key={cand.candidate_id}
                          className={`builder-candidate-card ${
                            checked ? 'is-selected' : ''
                          }`}
                          data-testid="builder-candidate-card"
                        >
                          <input
                            type="checkbox"
                            data-testid={`chk-builder-cand-${cIdx}`}
                            checked={checked}
                            disabled={!isInteractiveSelection || runningTurn}
                            onChange={(e) =>
                              onToggleCandidatePaper(cand.candidate_id, e.target.checked)
                            }
                          />
                          <div className="stack-sm" style={{ minWidth: 0, flex: '1 1 auto' }}>
                            <div
                              className="row-wrap"
                              style={{ justifyContent: 'space-between' }}
                            >
                              <strong className="wrap-anywhere">{cand.title}</strong>
                              <span
                                className={`tag ${
                                  cand.fetchable_via_whitelist
                                    ? 'tag-success'
                                    : 'tag-warning'
                                }`}
                              >
                                {cand.oa_status_label}
                              </span>
                            </div>
                            <div className="row-wrap meta-text">
                              {cand.year && <span>{cand.year}</span>}
                              {cand.journal && <span>· {cand.journal}</span>}
                              {cand.sources_hit.length > 0 && (
                                <span>· 来源：{cand.sources_hit.join(' / ')}</span>
                              )}
                              {cand.doi && (
                                <span className="code-id wrap-anywhere">
                                  · DOI: {cand.doi}
                                </span>
                              )}
                            </div>
                            <p className="meta-text wrap-anywhere">
                              推荐理由：{cand.recommendation_reason}
                            </p>
                          </div>
                        </label>
                      );
                    })}

                    {isInteractiveSelection && (
                      <div
                        className="row-wrap"
                        style={{ justifyContent: 'space-between', paddingTop: '4px' }}
                      >
                        <span className="meta-text">
                          也可直接在下方输入框回复自然语言增删论文或补搜新关键词
                        </span>
                        <button
                          type="button"
                          className={
                            primarySlot === 'confirm_papers' ? 'btn-primary' : ''
                          }
                          data-testid="btn-confirm-selection-extract"
                          disabled={runningTurn || selectedCandidateCount === 0}
                          onClick={() =>
                            onExecuteTurn({
                              text: `确认按已选的 ${selectedCandidateCount} 篇文献开始建本体抽取`,
                              action: 'start_extraction',
                            })
                          }
                        >
                          确认选文并开始建本体 ({selectedCandidateCount})
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {(msg.progress_logs?.length ?? 0) > 0 && (
                  <details className="agent-tool-trace">
                    <summary>
                      <span>执行阶段轨迹（{msg.progress_logs!.length} 条记录）</span>
                    </summary>
                    <div className="agent-tool-trace-list">
                      {msg.progress_logs!.map((lg, lIdx) => (
                        <div key={lIdx} className="meta-text wrap-anywhere">
                          {lg}
                        </div>
                      ))}
                    </div>
                  </details>
                )}

                {msg.metrics && (
                  <div
                    className="agent-metrics-bar"
                    data-testid="builder-turn-metrics"
                  >
                    <span>轮数 {msg.metrics.turns}</span>
                    <span>·</span>
                    <span>bash {msg.metrics.bash_calls} 次</span>
                    <span>·</span>
                    <span>
                      tokens {msg.metrics.input_tokens} / {msg.metrics.output_tokens}
                    </span>
                    <span>·</span>
                    <span>前缀缓存 {msg.metrics.cache_hit_rate_pct}%</span>
                    <span>·</span>
                    <span>耗时 {msg.metrics.elapsed_sec}s</span>
                    <span>·</span>
                    <span>费用 ${msg.metrics.cost_usd.toFixed(4)}</span>
                  </div>
                )}
              </div>
            );
          })
        )}

        {runningTurn && (
          <div
            className="agent-bubble-assistant"
            data-testid="builder-live-progress"
            role="status"
            aria-live="polite"
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <strong>{liveStageLabel || '正在执行建本体轮次…'}</strong>
              <span className="tag">运行中</span>
            </div>
            {liveLogs.length > 0 && (
              <div className="stack-sm">
                {liveLogs.slice(-4).map((lg, idx) => (
                  <p key={idx} className="meta-text wrap-anywhere">
                    {lg}
                  </p>
                ))}
              </div>
            )}
            {liveMetrics && (
              <div className="agent-metrics-bar">
                <span>轮数 {liveMetrics.turns}</span>
                <span>·</span>
                <span>bash {liveMetrics.bash_calls} 次</span>
                <span>·</span>
                <span>前缀缓存 {liveMetrics.cache_hit_rate_pct}%</span>
                <span>·</span>
                <span>耗时 {liveMetrics.elapsed_sec}s</span>
              </div>
            )}
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      <form
        className={`chat-composer-form ${dragActive ? 'is-drag-active' : ''}`}
        onDragOver={(e) => {
          e.preventDefault();
          onSetDragActive(true);
        }}
        onDragLeave={() => onSetDragActive(false)}
        onDrop={(e) => {
          e.preventDefault();
          onSetDragActive(false);
          if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
            onUploadFiles(e.dataTransfer.files);
          }
        }}
        onSubmit={(e) => {
          e.preventDefault();
          onExecuteTurn({ text: input });
        }}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.xml,application/pdf,application/xml,text/xml"
          multiple
          data-testid="builder-upload-input"
          style={{ display: 'none' }}
          onChange={(e) => {
            if (e.target.files && e.target.files.length > 0) {
              onUploadFiles(e.target.files);
            }
          }}
        />

        {(activeSession?.materials?.length ?? 0) > 0 && (
          <div className="row-wrap" data-testid="builder-attached-materials-bar">
            <span className="meta-text">材料箱 ({activeSession!.materials.length})：</span>
            {activeSession!.materials.slice(0, 4).map((mat) => (
              <button
                key={mat.source_id}
                type="button"
                className="tag"
                data-testid={`builder-material-chip-${mat.source_id}`}
                onClick={onOpenMaterialsTab}
              >
                {mat.title.slice(0, 26)} ({mat.block_count}段)
              </button>
            ))}
          </div>
        )}

        <BuilderSlashCommandBar
          input={input}
          activeIndex={slashIndex}
          disabled={runningTurn}
          onSelectCommand={handleApplySlashCommand}
        />

        <textarea
          ref={textareaRef}
          data-testid="builder-chat-input"
          rows={3}
          value={input}
          disabled={runningTurn}
          onChange={(e) => {
            onChangeInput(e.target.value);
            setSlashIndex(0);
          }}
          onKeyDown={(e) => {
            const matches = getMatchingSlashCommands(input);
            if (matches.length > 0) {
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSlashIndex((prev) => (prev + 1) % matches.length);
                return;
              }
              if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSlashIndex((prev) => (prev - 1 + matches.length) % matches.length);
                return;
              }
              if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey && isIncompleteSlashPrefix(input))) {
                e.preventDefault();
                handleApplySlashCommand(matches[slashIndex % matches.length]);
                return;
              }
            }
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              onExecuteTurn({ text: input });
            }
          }}
          placeholder={
            privateDraft
              ? '输入提问或修改探讨（默认只读不改稿）；确认方案后回复“好，按你刚说的改”或用 /refine 直接改稿…'
              : activeSession?.status === 'awaiting_selection'
                ? '用 /search 补搜关键词、在上方勾选文献，或输入 /build 开始构建草稿…'
                : '输入建模议题（或输入 / 呼出 /search · /build · /refine 命令；支持拖拽上传本地 PDF/XML）…'
          }
        />

        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <div className="row-wrap">
            <button
              type="button"
              data-testid="btn-builder-upload-trigger"
              disabled={uploadingFile || runningTurn}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploadingFile ? '解析上传中…' : '上传 PDF/XML'}
            </button>
            <span className="meta-text">
              草稿打磨期间仅存于本会话私有空间，点右侧「提交为待审草稿」后才进入变更与发版
            </span>
          </div>

          <div className="row-wrap">
            {runningTurn && onStopTurn && (
              <button
                type="button"
                className="btn-danger-ghost"
                data-testid="btn-builder-stop"
                onClick={onStopTurn}
              >
                停止生成
              </button>
            )}
            <button
              type="submit"
              className={primarySlot === 'send' ? 'btn-primary' : ''}
              data-testid="btn-builder-send"
              disabled={runningTurn || !input.trim()}
            >
              {runningTurn ? '执行中…' : '发送'}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
};
