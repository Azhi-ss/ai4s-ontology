import React from 'react';
import type {
  AgentModeId,
  AtlasModuleId,
  DomainInfo,
  OntologyBundle,
  QaModuleRedirectSpec,
  QaPrefillRequest,
} from '../types/ontology';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import '../styles/chat-workspace-clean.css';
import { ChatMessageStream } from './chat/ChatMessageStream';
import {
  ChatModelSettingsForm,
  ChatSessionSidebar,
  ChatWorkspaceHeader,
  useAgentConfigState,
} from './chat/ChatSettingsAndSidebar';
import { QaResearchCanvas } from './chat/QaResearchCanvas';
import { QaSplitResizer, useSplitPaneRatio } from './chat/QaSplitResizer';
import { formatLockedScopeBadge } from './chat/qaScopeHelpers';
import { formatDisplayVersion } from '../utils/versionFormat';
import { useInlineModelSelector } from '../hooks/useInlineModelSelector';
import { useQaWorkspaceController } from './chat/useQaWorkspaceController';

interface ChatWorkspaceProps {
  domains: DomainInfo[];
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  initialPrompt?: string;
  onClearInitialPrompt?: () => void;
  qaPrefill?: QaPrefillRequest | null;
  onConsumeQaPrefill?: () => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onSwitchAgentMode?: (mode: AgentModeId) => void;
  onBackToAgents?: () => void;
  onRedirectToQa?: (spec: QaModuleRedirectSpec) => void;
  onRedirectToBuilder?: (spec: QaModuleRedirectSpec) => void;
  onViewModuleInPanorama?: (moduleId: AtlasModuleId) => void;
}

export const ChatWorkspace: React.FC<ChatWorkspaceProps> = ({
  domains,
  domainId,
  domainName,
  version,
  bundle,
  initialPrompt = '',
  onClearInitialPrompt,
  qaPrefill,
  onConsumeQaPrefill,
  onLocateInAtlas,
  onBackToAgents,
  onRedirectToQa,
  onRedirectToBuilder,
  onViewModuleInPanorama,
}) => {
  const cfg = useAgentConfigState();
  const modelSel = useInlineModelSelector({
    agentConfig: cfg.agentConfig,
    onRefreshConfig: cfg.loadConfig,
  });
  const split = useSplitPaneRatio();
  const qa = useQaWorkspaceController({
    domains,
    domainId,
    domainName,
    version,
    bundle,
    initialPrompt,
    onClearInitialPrompt,
    qaPrefill,
    onConsumeQaPrefill,
    selectedModelId: modelSel.requestModelId,
  });

  const layoutClassName = [
    'agent-hub-body',
    'qa-split-layout',
    qa.inConversation ? 'is-dual-stage' : 'is-empty-home',
    qa.showSessionCol ? 'with-sessions' : 'no-sessions',
  ].join(' ');

  const toolbarScopeSummary =
    qa.selectedScopes.length === 1
      ? `${
          qa.selectedScopes[0].module_id
            ? formatLockedScopeBadge(
                qa.getDomainDisplayName(qa.selectedScopes[0].domain_id),
                qa.selectedScopes[0].module_id,
              )
            : qa.getDomainDisplayName(qa.selectedScopes[0].domain_id)
        } · ${formatDisplayVersion(qa.selectedScopes[0].version)}`
      : qa.selectedScopes.length > 1
        ? `已选 ${qa.selectedScopes.length} 个知识库`
        : '未选知识库';

  return (
    <section
      className="page-surface qa-atlas-surface agent-hub-shell"
      data-testid="qa-drawer"
      aria-label="智能问答工作区"
    >
      <ChatWorkspaceHeader
        showSessionCol={qa.showSessionCol}
        showCanvas={qa.showCanvas}
        inConversation={qa.inConversation}
        sessionCount={qa.sessions.length}
        showSettings={cfg.showSettings}
        webSearchEnabled={qa.webSearchEnabled}
        toolbarScopeSummary={toolbarScopeSummary}
        agentConfig={cfg.agentConfig}
        onBackToAgents={onBackToAgents}
        onToggleSessionCol={() => qa.setShowSessionCol((prev) => !prev)}
        onToggleCanvas={() => qa.setShowCanvas((prev) => !prev)}
        onStartNewDraft={qa.handleStartNewDraft}
        onToggleSettings={() => cfg.setShowSettings((prev) => !prev)}
      />

      {cfg.showSettings && (
        <ChatModelSettingsForm
          agentConfig={cfg.agentConfig}
          cfgMode={cfg.cfgMode}
          cfgCandidateId={cfg.cfgCandidateId}
          cfgBaseUrl={cfg.cfgBaseUrl}
          cfgModel={cfg.cfgModel}
          cfgApiKey={cfg.cfgApiKey}
          cfgBusy={cfg.cfgBusy}
          cfgMsg={cfg.cfgMsg}
          onChangeCfgMode={cfg.setCfgMode}
          onChangeCfgCandidateId={cfg.setCfgCandidateId}
          onChangeCfgBaseUrl={cfg.setCfgBaseUrl}
          onChangeCfgModel={cfg.setCfgModel}
          onChangeCfgApiKey={cfg.setCfgApiKey}
          onSaveConfig={cfg.handleSaveConfig}
          onClose={() => cfg.setShowSettings(false)}
        />
      )}

      <div className={layoutClassName} data-testid="qa-split-layout">
        {qa.showSessionCol && (
          <ChatSessionSidebar
            sessions={qa.sessions}
            activeSessionId={qa.activeSessionId}
            streamingSessionIds={qa.streamingSessionIds}
            onStartNewDraft={qa.handleStartNewDraft}
            onSelectSession={(sid) => void qa.handleSelectSession(sid)}
            onPinSession={(sid, nextPinned) => void qa.handlePinSession(sid, nextPinned)}
            onRenameSession={(sid, nextTitle) => void qa.handleRenameSession(sid, nextTitle)}
            onDeleteSession={(sid) => void qa.handleDeleteSession(sid)}
            onCollapseSidebar={() => qa.setShowSessionCol(false)}
            formatCompactScopes={qa.formatCompactScopes}
          />
        )}

        <div
          ref={qa.inConversation && qa.showCanvas ? split.containerRef : undefined}
          data-agent-main-stage="true"
          className={`agent-hub-main-stage ${
            qa.inConversation
              ? `qa-dual-stage ${qa.showCanvas ? 'with-canvas' : 'no-canvas'}`
              : 'qa-home-host'
          }`}
          data-testid={qa.inConversation ? 'qa-dual-stage' : 'qa-home-host'}
          style={
            qa.inConversation && qa.showCanvas
              ? ({
                  '--qa-left-fr': `${split.leftPct}fr`,
                  '--qa-right-fr': `${Math.round((100 - split.leftPct) * 10) / 10}fr`,
                } as React.CSSProperties)
              : undefined
          }
        >
          <ChatMessageStream
            messages={qa.messages}
            parsedByMsgId={qa.parsedByMsgId}
            activeCanvasMsgId={qa.activeAssistantMsg?.id ?? null}
            activeCanvasTab={qa.activeCanvasTab}
            focusedFigureId={qa.focusedFigureId}
            highlightedRef={qa.highlightedRef}
            termNameByCode={qa.termNameByCode}
            scope={{
              domains,
              domainId,
              version,
              selectedScopes: qa.selectedScopes,
              selectedModuleId: qa.selectedModuleId,
              panoramaCoverage: qa.panoramaCoverage,
              versionChoiceByDomain: qa.versionChoiceByDomain,
              isLocked: qa.isLocked,
              scopeSyncError: qa.scopeSyncError,
              getDomainDisplayName: qa.getDomainDisplayName,
              onStartNewDraft: qa.handleStartNewDraft,
              onToggleScopeDomain: qa.handleToggleScopeDomain,
              onChangeScopeVersion: qa.handleChangeScopeVersion,
              onSelectModule: qa.handleSelectModule,
            }}
            composer={{
              starterPrompts: qa.starterPrompts,
              streaming: qa.streaming,
              input: qa.input,
              webSearchEnabled: qa.webSearchEnabled,
              attachments: qa.qaAttachments,
              uploadingAttachment: qa.uploadingAttachment,
              uploadAttachmentError: qa.uploadAttachmentError,
              fileInputRef: qa.qaFileInputRef,
              agentConfig: modelSel.agentConfig,
              selectedModelValue: modelSel.selectedModelValue,
              modelOptions: modelSel.modelOptions,
              modelSelectDisabled: modelSel.switchingModel,
              onSelectModel: (val) => void modelSel.handleSelectModel(val),
              onUploadFiles: (files) => void qa.handleUploadQaFiles(files),
              onRemoveAttachment: (aid) => void qa.handleRemoveQaAttachment(aid),
              onDismissUploadError: qa.dismissUploadAttachmentError,
              messagesEndRef: qa.messagesEndRef,
              onChangeInput: qa.setInput,
              onToggleWebSearch: qa.handleToggleWebSearch,
              onSend: (overrideQ) => void qa.handleSend(overrideQ),
              onStop: qa.handleStop,
            }}
            actions={{
              onLocateInAtlas,
              onOpenCitationLiterature: qa.handleOpenCitationLiterature,
              onHighlightCitationRef: qa.handleHighlightCitationRef,
              onOpenInlineLiterature: qa.handleOpenInlineLiterature,
              onSelectFigureAnchor: qa.handleSelectFigureAnchor,
              onBindTurnToCanvas: qa.handleBindTurnToCanvas,
              onRedirectToQa,
              onRedirectToBuilder,
              onViewModuleInPanorama,
            }}
          />

          {qa.inConversation && qa.showCanvas && (
            <QaSplitResizer
              leftPct={split.leftPct}
              isDragging={split.isDragging}
              onPointerDown={split.handlePointerDown}
              onKeyDown={split.handleKeyDown}
              onReset={split.resetRatio}
              onUnmount={split.cancelDrag}
            />
          )}

          {qa.inConversation && qa.showCanvas && (
            <QaResearchCanvas
              activeTab={qa.activeCanvasTab}
              onSelectTab={qa.handleSelectCanvasTab}
              parsedRich={qa.activeParsedRich}
              activeCitations={qa.activeCitations}
              activeAnswerContent={qa.activeAssistantMsg?.content ?? ''}
              hasAssistantTurn={Boolean(
                qa.activeAssistantMsg && !qa.activeAssistantMsg.streaming,
              )}
              isStreamingTurn={Boolean(qa.activeAssistantMsg?.streaming)}
              boundTurnLabel={qa.boundTurnLabel}
              onResetToLatestTurn={qa.handleResetToLatestTurn}
              highlightedRef={qa.highlightedRef}
              selectedScopes={qa.selectedScopes}
              domainId={domainId}
              getDomainDisplayName={qa.getDomainDisplayName}
              onHighlightRef={(refNum) =>
                qa.handleHighlightCitationRef(refNum, qa.activeAssistantMsg?.id)
              }
              onOpenCitationLiterature={qa.handleOpenCitationLiterature}
            />
          )}
        </div>
      </div>

      <LiteratureReaderDrawer
        request={qa.litRequest}
        domainDisplayName={
          qa.litRequest ? qa.getDomainDisplayName(qa.litRequest.domainId) : undefined
        }
        onClose={() => qa.setLitRequest(null)}
      />
    </section>
  );
};
