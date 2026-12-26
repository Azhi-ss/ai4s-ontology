import React, { useRef, useState } from 'react';
import { EditTargetIcon } from '../common/ChromeIconButtons';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type DomainInfo,
  type ExtractionJobMetrics,
  type ExtractionMode,
  type ExtractionSessionCandidatePaper,
  type ExtractionSessionDetail,
  type ExtractionSessionPrivateDraft,
  type PanoramaCoverageResponse,
} from '../../types/ontology';
import { MarkdownAnswer } from '../MarkdownAnswer';
import {
  BuilderSlashCommandBar,
  type BuilderSlashCommandItem,
  getMatchingSlashCommands,
  isIncompleteSlashPrefix,
} from './BuilderSlashCommandBar';
import { BuilderTargetPicker } from './BuilderTargetPicker';
import { formatBuilderModuleBadge, isValidAtlasModule } from './builderTargetHelpers';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';

export interface BuilderTargetConfigGroup {
  domains: DomainInfo[];
  selectedDomainInfo: DomainInfo | null;
  isTargetLocked: boolean;
  draftMode: ExtractionMode;
  draftDomainId: string;
  draftBaselineVersion: string;
  draftColdDomainId: string;
  draftColdDomainName: string;
  draftTargetModuleId: AtlasModuleId | '';
  panoramaCoverage: PanoramaCoverageResponse | null;
  creatingSession?: boolean;
  onStartNewSessionDraft: () => void;
  onRequestSwitchTarget: () => void;
  onChangeDraftMode: (mode: ExtractionMode) => void;
  onChangeDraftDomain: (domainId: string) => void;
  onChangeDraftBaselineVersion: (ver: string) => void;
  onChangeDraftColdDomainId: (id: string) => void;
  onChangeDraftColdDomainName: (name: string) => void;
  onChangeTargetModuleId: (moduleId: AtlasModuleId | '') => void;
  onConfirmCreateSession?: () => void;
}

export interface BuilderTurnStatusGroup {
  activeSession: ExtractionSessionDetail | null;
  privateDraft: ExtractionSessionPrivateDraft | null;
  latestSelectionMsgId: string | null;
  selectedCandidateCount: number;
  primarySlot: 'confirm_papers' | 'submit_draft' | 'send';
  runningTurn: boolean;
  stoppingTurn?: boolean;
  stoppedNotice?: string | null;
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
    draftColdDomainId,
    draftColdDomainName,
    draftTargetModuleId,
    panoramaCoverage,
    creatingSession = false,
    onRequestSwitchTarget,
    onChangeDraftMode,
    onChangeDraftDomain,
    onChangeDraftBaselineVersion,
    onChangeDraftColdDomainId,
    onChangeDraftColdDomainName,
    onChangeTargetModuleId,
    onConfirmCreateSession,
  } = target;
  const {
    activeSession,
    privateDraft,
    latestSelectionMsgId,
    selectedCandidateCount,
    primarySlot,
    runningTurn,
    stoppingTurn = false,
    stoppedNotice = null,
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

  const lockedModId = activeSession?.target_module_id;
  const lockedModMeta =
    lockedModId && isValidAtlasModule(lockedModId)
      ? ATLAS_V1_MODULE_MAP[lockedModId]
      : null;

  const g12Errors = (privateDraft?.gate_report?.errors ?? []).filter((iss) =>
    (iss.rule_id || '').toUpperCase().includes('G12'),
  );
  const g12Warnings = (privateDraft?.gate_report?.warnings ?? []).filter((iss) =>
    (iss.rule_id || '').toUpperCase().includes('G12'),
  );
  const hasG12Issues = g12Errors.length > 0 || g12Warnings.length > 0;

  return (
    <div
      className="chat-main-stream"
      data-testid="builder-chat-main"
      aria-label="建本体对话主区"
    >
      {isTargetLocked && activeSession ? (
        <div className="builder-locked-wrap">
          <div
            className="qa-scope-locked-bar builder-locked-bar"
            data-testid="builder-target-locked-bar"
            role="region"
            aria-label="已锁定建模目标"
          >
            <div className="builder-locked-main">
              <span
                className={`builder-module-badge ${
                  lockedModMeta?.domain === 'epistemic'
                    ? 'is-epistemic'
                    : lockedModMeta
                      ? ''
                      : 'is-legacy'
                }`}
                data-testid="builder-locked-module-badge"
              >
                {formatBuilderModuleBadge(lockedModId)}
              </span>
              <span
                className="builder-locked-scope"
                title={
                  activeSession.mode === 'cold_start'
                    ? undefined
                    : formatVersionTitle(activeSession.baseline_version)
                }
              >
                {activeSession.mode === 'cold_start'
                  ? `从零建新领域 · ${activeSession.domain_name || activeSession.domain_id}`
                  : `已有领域增量 · ${activeSession.domain_name || activeSession.domain_id} @ ${formatDisplayVersion(activeSession.baseline_version)}`}
              </span>
            </div>
            <button
              type="button"
              className="chrome-ghost-action builder-locked-switch"
              data-testid="btn-builder-switch-target-new"
              disabled={runningTurn}
              title={
                runningTurn
                  ? '请先停止当前生成后再切换目标'
                  : '在当前页选择新材料/模块并开启新目标会话'
              }
              onClick={onRequestSwitchTarget}
            >
              <EditTargetIcon size={14} />
              <span>切换目标</span>
            </button>
          </div>
          {lockedModMeta && (
            <details
              className={`builder-boundary-details ${
                lockedModMeta.domain === 'epistemic' ? 'is-epistemic' : ''
              }`}
              data-testid="builder-locked-module-boundary"
            >
              <summary>
              模块边界 · {lockedModMeta.name}
              </summary>
              <p>
                {lockedModMeta.boundarySummary}
                <br />
                禁入内容：{lockedModMeta.negativeBoundary}
              </p>
            </details>
          )}
        </div>
      ) : (
        <BuilderTargetPicker
          domains={domains}
          selectedDomainInfo={selectedDomainInfo}
          draftMode={draftMode}
          draftDomainId={draftDomainId}
          draftBaselineVersion={draftBaselineVersion}
          draftColdDomainId={draftColdDomainId}
          draftColdDomainName={draftColdDomainName}
          draftTargetModuleId={draftTargetModuleId}
          panoramaCoverage={panoramaCoverage}
          disabled={runningTurn}
          creatingSession={creatingSession}
          onChangeDraftMode={onChangeDraftMode}
          onChangeDraftDomain={onChangeDraftDomain}
          onChangeDraftBaselineVersion={onChangeDraftBaselineVersion}
          onChangeDraftColdDomainId={onChangeDraftColdDomainId}
          onChangeDraftColdDomainName={onChangeDraftColdDomainName}
          onChangeTargetModuleId={onChangeTargetModuleId}
          onConfirmCreateSession={onConfirmCreateSession}
        />
      )}

      {hasG12Issues && (
        <div
          className={`builder-g12-diagnostics ${
            g12Errors.length === 0 ? 'is-warning-only' : ''
          }`}
          data-testid="builder-g12-diagnostics"
          role="alert"
        >
          <div className="builder-g12-head">
            <strong>G12_MODULE_BOUNDARY · 单模块边界门禁诊断</strong>
            <span className={`tag ${g12Errors.length > 0 ? 'tag-error' : 'tag-warning'}`}>
              {g12Errors.length > 0
                ? `${g12Errors.length} 项越界拦截`
                : `${g12Warnings.length} 项越界提示`}
            </span>
          </div>
          {g12Errors.map((errItem, idx) => (
            <span key={`g12e-${idx}`} className="wrap-anywhere">
              拦截 [{errItem.rule_id}]{errItem.code ? ` ${errItem.code}: ` : ' '}
              {errItem.message}
            </span>
          ))}
          {g12Warnings.map((warnItem, idx) => (
            <span key={`g12w-${idx}`} className="wrap-anywhere">
              提示 [{warnItem.rule_id}]{warnItem.code ? ` ${warnItem.code}: ` : ' '}
              {warnItem.message}
            </span>
          ))}
        </div>
      )}

      <div className="chat-messages-scroll" data-testid="builder-message-list">
        {!activeSession || (activeSession.messages?.length ?? 0) === 0 ? (
          <div className="builder-welcome">
            <h3>想建哪一块本体？</h3>
            <p>输入议题搜文献，或直接上传 PDF / XML；勾选确认后在沙箱内生成草稿。</p>
            <div className="chat-starter-grid builder-starter-grid">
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

            const liveSelectedById = new Map<string, boolean>(
              (activeSession.candidate_papers ?? []).map((cp) => [
                cp.candidate_id,
                Boolean(cp.selected),
              ]),
            );
            const materialSourceIds = new Set(
              (activeSession.materials ?? []).map((m) => m.source_id),
            );
            const materialDois = new Set(
              (activeSession.materials ?? [])
                .map((m) => (m.doi || '').trim().toLowerCase())
                .filter(Boolean),
            );
            const resolveCardChecked = (cand: ExtractionSessionCandidatePaper): boolean => {
              if (isInteractiveSelection) return Boolean(cand.selected);
              if (liveSelectedById.has(cand.candidate_id)) {
                return Boolean(liveSelectedById.get(cand.candidate_id));
              }
              if (cand.source_id && materialSourceIds.has(cand.source_id)) return true;
              const candDoi = (cand.doi || '').trim().toLowerCase();
              if (candDoi && materialDois.has(candDoi)) return true;
              return false;
            };
            const displayedSelectedCount = isInteractiveSelection
              ? selectedCandidateCount
              : cardsToRender.filter(resolveCardChecked).length;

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
                      <span className="builder-cards-label">
                        候选文献 {cardsToRender.length} 篇 ·{' '}
                        {isInteractiveSelection ? '已选' : '实际采用'}{' '}
                        {displayedSelectedCount} 篇
                      </span>
                    </div>

                    {cardsToRender.map((cand, cIdx) => {
                      const checked = resolveCardChecked(cand);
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
                        className="row-wrap builder-confirm-row"
                        style={{ justifyContent: 'flex-end', paddingTop: '4px' }}
                      >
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
                  <details
                    className="agent-tool-trace"
                    open={
                      msg.turn_kind === 'system_notice' &&
                      msg.content.includes('已停止')
                    }
                  >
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
                  <details className="builder-metrics-details">
                    <summary>运行指标</summary>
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
                  </details>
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
        {!runningTurn && (stoppedNotice || activeSession?.stage === 'stopped') && (
          <div
            className="builder-stopped-banner"
            data-testid="builder-stopped-banner"
            role="status"
          >
            <span>
              {stoppedNotice || '已停止生成，已保留当前对话与已执行步骤，可继续输入调整或重新发送。'}
            </span>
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
              ? '继续提问或讨论；用 /refine 直接改稿…'
              : activeSession?.status === 'awaiting_selection'
                ? '用 /search 补搜，勾选文献后输入 /build 开始构建…'
                : '输入建模议题，或拖拽上传 PDF / XML…'
          }
        />

        <div className="builder-composer-footer">
          <div className="row-wrap">
            <button
              type="button"
              data-testid="btn-builder-upload-trigger"
              disabled={uploadingFile || runningTurn}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploadingFile ? '解析上传中…' : '上传 PDF / XML'}
            </button>
          </div>

          <div className="row-wrap">
            {runningTurn && onStopTurn && (
              <button
                type="button"
                className="btn-danger-ghost"
                data-testid="btn-builder-stop"
                disabled={stoppingTurn}
                onClick={onStopTurn}
              >
                {stoppingTurn ? '正在停止…' : '停止生成'}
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
