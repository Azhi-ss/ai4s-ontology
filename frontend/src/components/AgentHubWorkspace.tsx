import React, { useCallback, useEffect, useState } from 'react';
import {
  getAgentRunSnapshot,
  setBuilderViewState,
  setQaViewState,
} from '../state/agentRunManager';
import type {
  AgentModeId,
  AtlasModuleId,
  BuilderPrefillRequest,
  DomainInfo,
  OntologyBundle,
  QaModuleRedirectSpec,
  QaPrefillRequest,
} from '../types/ontology';
import { AgentEntryPlaza } from './AgentEntryPlaza';
import { LazyWorkspaceBoundary } from './LazyWorkspaces';
import type { LegacyBuilderBridgeRequest } from './OntologyBuilderWorkspace';

const LazyChatWorkspace = React.lazy(() =>
  import('./ChatWorkspace').then((m) => ({ default: m.ChatWorkspace })),
);

const LazyOntologyBuilderWorkspace = React.lazy(() =>
  import('./OntologyBuilderWorkspace').then((m) => ({
    default: m.OntologyBuilderWorkspace,
  })),
);

interface AgentHubWorkspaceProps {
  agentMode: AgentModeId;
  onChangeAgentMode: (mode: AgentModeId) => void;
  domains: DomainInfo[];
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  chatInitialPrompt?: string;
  onClearChatInitialPrompt?: () => void;
  qaPrefill?: QaPrefillRequest | null;
  onConsumeQaPrefill?: () => void;
  builderPrefill?: BuilderPrefillRequest | null;
  onConsumeBuilderPrefill?: () => void;
  legacyBuilderPrefill?: LegacyBuilderBridgeRequest | null;
  onConsumeLegacyBuilderPrefill?: () => void;
  onBridgeQaToBuilder: (opts: {
    domainId: string;
    baselineVersion: string;
    prefillPrompt: string;
  }) => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
  onRedirectToQa?: (spec: QaModuleRedirectSpec) => void;
  onRedirectToBuilder?: (spec: QaModuleRedirectSpec) => void;
  onViewModuleInPanorama?: (moduleId: AtlasModuleId) => void;
  onDraftImported?: (draftId: string) => void;
  onOpenSubmittedDraft: (opts: {
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  }) => void;
}

export const AgentHubWorkspace: React.FC<AgentHubWorkspaceProps> = ({
  agentMode,
  onChangeAgentMode,
  domains,
  domainId,
  domainName,
  version,
  bundle,
  chatInitialPrompt = '',
  onClearChatInitialPrompt,
  qaPrefill,
  onConsumeQaPrefill,
  builderPrefill,
  onConsumeBuilderPrefill,
  legacyBuilderPrefill,
  onConsumeLegacyBuilderPrefill,
  onLocateInAtlas,
  onRedirectToQa,
  onRedirectToBuilder,
  onViewModuleInPanorama,
  onOpenSubmittedDraft,
}) => {
  // Deep links from panorama / atlas / releases carry a prefill or initial prompt and
  // must land directly in the matching workspace, bypassing the entry plaza.
  const hasDirectEntryRequest =
    Boolean(qaPrefill) ||
    Boolean(builderPrefill) ||
    Boolean(legacyBuilderPrefill) ||
    Boolean(chatInitialPrompt);
  const [showPlaza, setShowPlaza] = useState(() => !hasDirectEntryRequest);

  useEffect(() => {
    if (hasDirectEntryRequest) setShowPlaza(false);
  }, [hasDirectEntryRequest]);

  const handleSwitchAgentMode = useCallback(
    (nextMode: AgentModeId) => {
      if (nextMode === agentMode) return;
      const snap = getAgentRunSnapshot();
      if (nextMode === 'builder') {
        setBuilderViewState({ showSessionCol: snap.qaView.showSessionCol });
      } else {
        setQaViewState({ showSessionCol: snap.builderView.showSessionCol });
      }
      onChangeAgentMode(nextMode);
    },
    [agentMode, onChangeAgentMode],
  );

  const handleEnterAgent = useCallback(
    (mode: AgentModeId) => {
      setBuilderViewState({ showSessionCol: false });
      setQaViewState({ showSessionCol: false });
      if (mode !== agentMode) {
        onChangeAgentMode(mode);
      }
      setShowPlaza(false);
    },
    [agentMode, onChangeAgentMode],
  );

  const handleBackToAgents = useCallback(() => setShowPlaza(true), []);

  if (showPlaza) {
    return <AgentEntryPlaza onEnterAgent={handleEnterAgent} />;
  }

  if (agentMode === 'builder') {
    return (
      <LazyWorkspaceBoundary
        label="正在加载本体构建智能体…"
        resetKey={`agent-${agentMode}`}
      >
        <LazyOntologyBuilderWorkspace
          domains={domains}
          currentDomainId={domainId}
          currentVersion={version}
          prefillRequest={builderPrefill}
          onConsumePrefillRequest={onConsumeBuilderPrefill}
          legacyPrefillRequest={legacyBuilderPrefill}
          onConsumeLegacyPrefillRequest={onConsumeLegacyBuilderPrefill}
          onSwitchAgentMode={handleSwitchAgentMode}
          onBackToAgents={handleBackToAgents}
          onLocateInAtlas={onLocateInAtlas}
          onOpenSubmittedDraft={onOpenSubmittedDraft}
        />
      </LazyWorkspaceBoundary>
    );
  }

  return (
    <LazyWorkspaceBoundary
      label="正在加载知识问答工作区…"
      resetKey={`agent-${agentMode}`}
    >
      <LazyChatWorkspace
        domains={domains}
        domainId={domainId}
        domainName={domainName}
        version={version}
        bundle={bundle}
        initialPrompt={chatInitialPrompt}
        onClearInitialPrompt={onClearChatInitialPrompt}
        qaPrefill={qaPrefill}
        onConsumeQaPrefill={onConsumeQaPrefill}
        onLocateInAtlas={onLocateInAtlas}
        onSwitchAgentMode={handleSwitchAgentMode}
        onBackToAgents={handleBackToAgents}
        onRedirectToQa={onRedirectToQa}
        onRedirectToBuilder={onRedirectToBuilder}
        onViewModuleInPanorama={onViewModuleInPanorama}
      />
    </LazyWorkspaceBoundary>
  );
};
