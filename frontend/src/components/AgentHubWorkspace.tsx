import React from 'react';
import type {
  AgentModeId,
  DomainInfo,
  OntologyBundle,
} from '../types/ontology';
import { ChatWorkspace } from './ChatWorkspace';
import {
  OntologyBuilderWorkspace,
  type BuilderPrefillRequest,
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
  builderPrefill?: BuilderPrefillRequest | null;
  onConsumeBuilderPrefill?: () => void;
  onBridgeQaToBuilder: (opts: {
    domainId: string;
    baselineVersion: string;
    prefillPrompt: string;
  }) => void;
  onLocateInAtlas: (code: string, targetDomainId?: string, targetVersion?: string) => void;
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
  builderPrefill,
  onConsumeBuilderPrefill,
  onBridgeQaToBuilder,
  onLocateInAtlas,
  onDraftImported,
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
      onLocateInAtlas={onLocateInAtlas}
      onDraftImported={onDraftImported}
      onSwitchAgentMode={onChangeAgentMode}
      onBridgeToBuilder={onBridgeQaToBuilder}
    />
  );
};
