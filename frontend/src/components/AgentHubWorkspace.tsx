import React from 'react';
import type {
  AgentModeId,
  AtlasModuleId,
  BuilderPrefillRequest,
  DomainInfo,
  OntologyBundle,
  QaModuleRedirectSpec,
  QaPrefillRequest,
} from '../types/ontology';
import { ChatWorkspace } from './ChatWorkspace';
import {
  OntologyBuilderWorkspace,
  type LegacyBuilderBridgeRequest,
} from './OntologyBuilderWorkspace';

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
  if (agentMode === 'builder') {
    return (
      <OntologyBuilderWorkspace
        domains={domains}
        currentDomainId={domainId}
        currentVersion={version}
        prefillRequest={builderPrefill}
        onConsumePrefillRequest={onConsumeBuilderPrefill}
        legacyPrefillRequest={legacyBuilderPrefill}
        onConsumeLegacyPrefillRequest={onConsumeLegacyBuilderPrefill}
        onSwitchAgentMode={onChangeAgentMode}
        onLocateInAtlas={onLocateInAtlas}
        onOpenSubmittedDraft={onOpenSubmittedDraft}
      />
    );
  }

  return (
    <ChatWorkspace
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
      onSwitchAgentMode={onChangeAgentMode}
      onRedirectToQa={onRedirectToQa}
      onRedirectToBuilder={onRedirectToBuilder}
      onViewModuleInPanorama={onViewModuleInPanorama}
    />
  );
};
