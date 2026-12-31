import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient, setUnauthorizedHandler } from './api/client';
import { AppGovernanceModals, type ProposalDraftState } from './components/AppGovernanceModals';
import { AccountAndTeamModal, AuthGateScreen } from './components/AuthGateAndModals';
import { DomainContextBar, DomainShell, type NavTabId } from './components/DomainShell';
import {
  LazyAgentHubWorkspace,
  LazyAtlasCanvas,
  LazyGapDrawer,
  LazyReviewReleaseCenter,
  LazyWorkspaceBoundary,
  preloadAtlasCanvas,
} from './components/LazyWorkspaces';
import type { LegacyBuilderBridgeRequest } from './components/OntologyBuilderWorkspace';
import { TopLayerPanorama } from './components/TopLayerPanorama';
import { buildQaStarterPrompts } from './components/chat/qaStarterPrompts';
import { isActionableGap } from './components/gapHelpers';
import { useDomainWorkspaceData } from './hooks/useDomainWorkspaceData';
import { resetAgentRunManagerState } from './state/agentRunManager';
import { setActiveStorageOwner } from './state/sessionStorageScope';
import type {
  AgentModeId,
  AtlasModuleFilterId,
  AtlasModuleId,
  AuthMeResponse,
  BuilderPrefillRequest,
  ChangeProposal,
  DomainRulesResponse,
  DraftDetailResponse,
  GapCandidate,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  QaModuleRedirectSpec,
  QaPrefillRequest,
  StageFilterId,
  UnifiedTermItem,
} from './types/ontology';

const makeReqId = (prefix: string) =>
  `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;

export const App: React.FC = () => {
  const [authChecking, setAuthChecking] = useState(true);
  const [authState, setAuthState] = useState<AuthMeResponse | null>(null);
  const [accountModalOpen, setAccountModalOpen] = useState(false);

  const [activeNav, setActiveNav] = useState<NavTabId>(() => {
    if (typeof window === 'undefined') return 'panorama';
    const params = new URLSearchParams(window.location.search);
    return params.get('tab') === 'atlas' ? 'atlas' : 'panorama';
  });
  const [agentMode, setAgentMode] = useState<AgentModeId>('qa');
  const [builderPrefill, setBuilderPrefill] = useState<BuilderPrefillRequest | null>(null);
  const [legacyBuilderPrefill, setLegacyBuilderPrefill] =
    useState<LegacyBuilderBridgeRequest | null>(null);
  const [qaPrefill, setQaPrefill] = useState<QaPrefillRequest | null>(null);
  const [panoramaHighlightModule, setPanoramaHighlightModule] =
    useState<AtlasModuleId | null>(null);
  const [atlasModuleFilter, setAtlasModuleFilter] =
    useState<AtlasModuleFilterId>('all');
  const [externalDraftTarget, setExternalDraftTarget] = useState<{
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  } | null>(null);

  const [stageFilter, setStageFilter] = useState<StageFilterId>('all');
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [selectedDraftId, setSelectedDraftId] = useState<string | null>(null);
  const [diffPreview, setDiffPreview] = useState<{
    domainId: string;
    title: string;
    bundle: OntologyBundle;
    entries: PatchEntry[];
  } | null>(null);

  // Drawers & Modals & Chat Prefill
  const [gapDrawerOpen, setGapDrawerOpen] = useState(false);
  const [rulesDrawerOpen, setRulesDrawerOpen] = useState(false);
  const [rulesData, setRulesData] = useState<DomainRulesResponse | null>(null);
  const [rulesLoading, setRulesLoading] = useState(false);
  const [rulesError, setRulesError] = useState<string | null>(null);
  const [chatInitialPrompt, setChatInitialPrompt] = useState<string>('');
  const pendingSelectedCodeRef = useRef<string | null>(null);

  // Change Proposal Composer Modal
  const [proposalDraft, setProposalDraft] = useState<ProposalDraftState | null>(null);
  const [proposalBusy, setProposalBusy] = useState(false);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  const canLoadData =
    !authChecking && (!authState?.auth_enabled || Boolean(authState?.authenticated));

  // Fetch the graph route and its G6 dependency while the panorama is visible.
  // The lazy boundary still controls rendering, so this changes only when bytes
  // are fetched and avoids a blank graph while the user switches tabs.
  useEffect(() => {
    if (canLoadData && activeNav !== 'atlas') preloadAtlasCanvas();
  }, [activeNav, canLoadData]);

  const handleDomainReset = useCallback(() => {
    const preservedCode = pendingSelectedCodeRef.current;
    pendingSelectedCodeRef.current = null;
    setSelectedCode(preservedCode);
    setSelectedDraftId(null);
    setDiffPreview(null);
  }, []);

  const {
    domains,
    selectedDomainId,
    setSelectedDomainId,
    selectedVersion,
    setSelectedVersion,
    contextError,
    bundleData,
    bundleLoading,
    bundleError,
    gaps,
    gapsLoading,
    proposals,
    drafts,
    releasesData,
    releasesLoading,
    pendingReleaseCount,
    refreshContext,
    refreshAfterGapChange,
    refreshReleasesCollections,
    refreshDomainCollections,
    refreshBundle,
    resetWorkspaceData,
  } = useDomainWorkspaceData({
    canLoad: canLoadData,
    activeNav,
    gapDrawerOpen,
    onDomainReset: handleDomainReset,
  });

  const prevAuthOwnerRef = useRef<string | null>(null);
  const activeAuthOwnerKey = authState?.auth_enabled
    ? (authState.user?.username ?? '__anon__')
    : 'local';

  useEffect(() => {
    setActiveStorageOwner(authState?.auth_enabled ? (authState.user?.username ?? null) : null);
    if (prevAuthOwnerRef.current !== null && prevAuthOwnerRef.current !== activeAuthOwnerKey) {
      resetAgentRunManagerState();
    }
    prevAuthOwnerRef.current = activeAuthOwnerKey;
  }, [activeAuthOwnerKey, authState?.auth_enabled, authState?.user?.username]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setAccountModalOpen(false);
      resetAgentRunManagerState();
      setActiveStorageOwner(null);
      resetWorkspaceData();
      setAuthState((prev) =>
        prev
          ? { ...prev, auth_enabled: true, authenticated: false, user: null }
          : {
              auth_enabled: true,
              authenticated: false,
              has_users: true,
              invite_required: true,
              user: null,
            },
      );
    });
    return () => setUnauthorizedHandler(null);
  }, [resetWorkspaceData]);

  useEffect(() => {
    const preferDomain =
      typeof window !== 'undefined'
        ? new URLSearchParams(window.location.search).get('domain') || undefined
        : undefined;
    let cancelled = false;
    const bootstrap = async () => {
      try {
        const me = await apiClient.getAuthMe();
        if (cancelled) return;
        setAuthState(me);
        if (!me.auth_enabled || me.authenticated) {
          await refreshContext(preferDomain);
        }
      } catch {
        // Fallback for older backends without /auth/me
        if (!cancelled) {
          await refreshContext(preferDomain);
        }
      } finally {
        if (!cancelled) setAuthChecking(false);
      }
    };
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSelectDomain = (domainId: string) => {
    const dom = domains.find((d) => d.id === domainId);
    setSelectedDomainId(domainId);
    setStageFilter('all');
    setAtlasModuleFilter('all');
    if (dom) {
      setSelectedVersion(dom.head_version);
    }
    if (typeof window !== 'undefined') {
      const url = new URL(window.location.href);
      if (url.searchParams.has('domain')) {
        url.searchParams.set('domain', domainId);
        window.history.replaceState({}, '', url.toString());
      }
    }
  };

  const handleOpenAtlasFromPanorama = (domainId: string, moduleId: AtlasModuleFilterId) => {
    const dom = domains.find((d) => d.id === domainId);
    setStageFilter('all');
    setSelectedDomainId(domainId);
    if (dom) setSelectedVersion(dom.head_version);
    setAtlasModuleFilter(moduleId);
    setActiveNav('atlas');
  };

  const handleOpenQaFromPanorama = (domainId: string, _moduleId?: AtlasModuleId | '') => {
    const dom = domains.find((d) => d.id === domainId);
    setSelectedDomainId(domainId);
    if (dom) setSelectedVersion(dom.head_version);
    setQaPrefill({
      request_id: makeReqId('qa-pano'),
      domain_id: domainId,
      module_id: '',
      prefer_existing_session: true,
      source: 'panorama',
    });
    setAgentMode('qa');
    setActiveNav('chat');
  };

  const handleOpenBuilderFromPanorama = (moduleId: AtlasModuleId, domainId?: string) => {
    if (domainId) {
      const dom = domains.find((d) => d.id === domainId);
      if (dom) {
        setSelectedDomainId(domainId);
        setSelectedVersion(dom.head_version);
      }
    }
    setBuilderPrefill({
      request_id: makeReqId('bld-pano'),
      target_module_id: moduleId,
      domain_id: domainId || undefined,
      source: 'panorama',
    });
    setAgentMode('builder');
    setActiveNav('chat');
  };

  const handleRedirectToQa = (spec: QaModuleRedirectSpec) => {
    const dom = domains.find((d) => d.id === spec.domain_id);
    if (dom) {
      setSelectedDomainId(dom.id);
      setSelectedVersion(
        spec.target_version && dom.release_versions.includes(spec.target_version)
          ? spec.target_version
          : dom.head_version,
      );
    }
    setQaPrefill({
      request_id: makeReqId('qa-redir'),
      domain_id: spec.domain_id,
      module_id: spec.target_module_id,
      question: spec.question,
      prefer_existing_session: true,
      source: 'qa-redirect',
    });
    setAgentMode('qa');
    setActiveNav('chat');
  };

  const handleRedirectToBuilder = (spec: QaModuleRedirectSpec) => {
    setBuilderPrefill({
      request_id: makeReqId('bld-redir'),
      domain_id: spec.domain_id,
      domain_name: spec.domain_name,
      target_module_id: spec.target_module_id,
      topic: spec.question,
      source: 'qa-redirect',
    });
    setAgentMode('builder');
    setActiveNav('chat');
  };

  const handleViewModuleInPanorama = (moduleId: AtlasModuleId) => {
    setPanoramaHighlightModule(moduleId);
    setActiveNav('panorama');
  };

  const handleOpenDomainRules = async () => {
    if (!selectedDomainId || !selectedVersion) return;
    setRulesDrawerOpen(true);
    setRulesLoading(true);
    setRulesError(null);
    try {
      const res = await apiClient.getDomainRules(selectedDomainId, selectedVersion);
      setRulesData(res);
    } catch (err) {
      setRulesError(err instanceof Error ? err.message : '加载领域抽取规则失败');
    } finally {
      setRulesLoading(false);
    }
  };

  const handleProposeFromNode = (term: UnifiedTermItem, stages: ProcessStageId[]) => {
    const inferredMod =
      bundleData?.atlas_primary_module?.[term.code] ??
      bundleData?.atlas_module_assignments?.[term.code]?.[0] ??
      (atlasModuleFilter !== 'all' ? atlasModuleFilter : null);
    setProposalError(null);
    setProposalDraft({
      target_code: term.code,
      stage: stages[0] ?? null,
      module_id: inferredMod,
      gap_id: null,
      title: `修订 ${term.name} (${term.code})`,
      rationale: '',
      proposed_change_text: JSON.stringify(
        {
          code: term.code,
          action: 'refine_definition_or_evidence',
        },
        null,
        2,
      ),
    });
  };

  const handleConvertGapToProposal = (gap: GapCandidate) => {
    setProposalError(null);
    setProposalDraft({
      target_code: gap.target_code ?? null,
      stage: gap.stage ?? null,
      module_id: (gap.module_id as AtlasModuleId | null | undefined) ?? null,
      gap_id: gap.gap_id,
      title: `补全缺口：${gap.summary.slice(0, 48)}`,
      rationale: gap.evidence_detail || gap.summary,
      proposed_change_text: JSON.stringify(
        {
          gap_id: gap.gap_id,
          gap_type: gap.gap_type,
          target_code: gap.target_code ?? null,
          module_id: gap.module_id ?? null,
        },
        null,
        2,
      ),
    });
  };

  const handleOpenBuilderFromProposal = (prop: ChangeProposal) => {
    const modId: AtlasModuleId =
      (prop.module_id as AtlasModuleId | null | undefined) || 'M2';
    setBuilderPrefill({
      request_id: makeReqId('bld-prop'),
      domain_id: prop.domain_id || selectedDomainId,
      domain_name: domainName,
      target_module_id: modId,
      topic: `${prop.title}：${prop.rationale}`.trim(),
      source: 'atlas',
    });
    setAgentMode('builder');
    setActiveNav('chat');
  };

  const handleSubmitProposal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!proposalDraft || !selectedDomainId) return;
    setProposalBusy(true);
    setProposalError(null);
    try {
      let parsedChange: Record<string, unknown> = {};
      if (proposalDraft.proposed_change_text.trim()) {
        try {
          parsedChange = JSON.parse(proposalDraft.proposed_change_text) as Record<
            string,
            unknown
          >;
        } catch {
          parsedChange = { note: proposalDraft.proposed_change_text };
        }
      }

      await apiClient.createProposal(selectedDomainId, {
        target_code: proposalDraft.target_code,
        stage: proposalDraft.stage,
        module_id: proposalDraft.module_id,
        gap_id: proposalDraft.gap_id,
        title: proposalDraft.title.trim(),
        rationale: proposalDraft.rationale.trim() || proposalDraft.title.trim(),
        proposed_change: parsedChange,
      });

      setProposalDraft(null);
      setGapDrawerOpen(false);
      setToastMessage('已创建变更提案，可在「变更与发版」待处理队列中查看。');
      await refreshDomainCollections(selectedDomainId);
    } catch (err) {
      setProposalError(err instanceof Error ? err.message : '提交变更提案失败');
    } finally {
      setProposalBusy(false);
    }
  };

  const handleDraftImported = async (detail: DraftDetailResponse) => {
    setSelectedDraftId(detail.draft.draft_id);
    await refreshReleasesCollections(selectedDomainId);
  };

  const handleReleaseSucceeded = async (newVersion: string) => {
    await refreshContext(selectedDomainId, newVersion);
    setSelectedVersion(newVersion);
    await Promise.all([
      refreshDomainCollections(selectedDomainId),
      refreshBundle(selectedDomainId, newVersion, true),
    ]);
    setToastMessage(`已批准发版 ${newVersion} 并完成数据仓 Git 打标。`);
  };

  const currentDomain = domains.find((d) => d.id === selectedDomainId);
  const domainName = currentDomain?.display_name ?? selectedDomainId;
  const headVersion = currentDomain?.head_version ?? selectedVersion;

  const actionableGapCount = gaps.filter(isActionableGap).length;

  if (authChecking) {
    return (
      <div className="app-loading-screen">
        正在加载 AI4S Ontology…
      </div>
    );
  }

  if (authState?.auth_enabled && !authState.authenticated) {
    return (
      <AuthGateScreen
        onAuthenticated={(user) => {
          setAuthState({
            auth_enabled: true,
            authenticated: true,
            has_users: true,
            invite_required: authState.invite_required,
            user,
          });
          const preferDomain =
            typeof window !== 'undefined'
              ? new URLSearchParams(window.location.search).get('domain') || undefined
              : undefined;
          void refreshContext(preferDomain);
        }}
      />
    );
  }

  return (
    <div className="app-shell">
      <DomainShell
        authEnabled={Boolean(authState?.auth_enabled)}
        authUser={authState?.user ?? null}
        onOpenAccountModal={() => setAccountModalOpen(true)}
        activeNav={activeNav}
        pendingReleaseCount={pendingReleaseCount}
        onChangeNav={setActiveNav}
      />

      <main className="app-main">
        {contextError && (
          <div className="banner banner-error">
            <span>{contextError}</span>
            <button type="button" onClick={() => void refreshContext()}>
              重试连接
            </button>
          </div>
        )}

        {toastMessage && (
          <div className="banner banner-success">
            <span>{toastMessage}</span>
            <button type="button" onClick={() => setToastMessage(null)}>
              知道了
            </button>
          </div>
        )}

        {activeNav === 'panorama' && (
          <TopLayerPanorama
            activeDomainId={selectedDomainId}
            highlightModuleId={panoramaHighlightModule}
            onSelectDomainAndAtlasModule={handleOpenAtlasFromPanorama}
            onOpenQaForModule={handleOpenQaFromPanorama}
            onOpenBuilderForModule={handleOpenBuilderFromPanorama}
            onClearHighlight={() => setPanoramaHighlightModule(null)}
          />
        )}

        {activeNav === 'atlas' && (
          <>
            <DomainContextBar
              domains={domains}
              selectedDomainId={selectedDomainId}
              selectedVersion={selectedVersion}
              onSelectDomain={handleSelectDomain}
              onSelectVersion={setSelectedVersion}
            />
            <LazyWorkspaceBoundary
              label="正在加载本体图谱画布…"
              resetKey={`atlas-${selectedDomainId}`}
            >
              <LazyAtlasCanvas
                bundle={
                  diffPreview && diffPreview.domainId === selectedDomainId
                    ? diffPreview.bundle
                    : bundleData?.bundle ?? null
                }
                domainId={selectedDomainId}
                selectedVersion={selectedVersion}
                gapCount={actionableGapCount}
                stageAssignments={bundleData?.stage_assignments ?? {}}
                stageCounts={bundleData?.stage_counts ?? {}}
                stageFilter={stageFilter}
                onStageFilterChange={setStageFilter}
                atlasModuleAssignments={bundleData?.atlas_module_assignments}
                atlasPrimaryModule={bundleData?.atlas_primary_module}
                atlasModuleCounts={bundleData?.atlas_module_counts}
                moduleMaturity={bundleData?.module_maturity}
                crossModuleEdgeCount={bundleData?.cross_module_edge_count}
                atlasModuleFilter={atlasModuleFilter}
                onAtlasModuleFilterChange={setAtlasModuleFilter}
                onExpandModuleInBuilder={(modId) =>
                  handleOpenBuilderFromPanorama(modId, selectedDomainId)
                }
                selectedCode={selectedCode}
                onSelectCode={(code) => setSelectedCode(code)}
                onProposeFromNode={handleProposeFromNode}
                onAskFromNode={(term) => {
                  setQaPrefill({
                    request_id: makeReqId('qa-atlas'),
                    domain_id: selectedDomainId,
                    module_id: '',
                    question: `${domainName}领域的「${term.name}」是什么？有哪些关键约束、典型工艺或性能参数以及文献依据？`,
                    prefer_existing_session: false,
                    source: 'atlas',
                  });
                  setAgentMode('qa');
                  setActiveNav('chat');
                }}
                onOpenGapDrawer={() => setGapDrawerOpen(true)}
                onOpenDomainRules={handleOpenDomainRules}
                diffEntries={
                  diffPreview && diffPreview.domainId === selectedDomainId
                    ? diffPreview.entries
                    : []
                }
                diffTitle={
                  diffPreview && diffPreview.domainId === selectedDomainId
                    ? diffPreview.title
                    : null
                }
                onClearDiffPreview={() => setDiffPreview(null)}
                loading={bundleLoading}
                error={bundleError}
              />
            </LazyWorkspaceBoundary>
          </>
        )}

        {activeNav === 'chat' && (
          <LazyWorkspaceBoundary
            label="正在加载智能体工作区…"
            resetKey={`chat-${activeAuthOwnerKey}-${selectedDomainId}`}
          >
            <LazyAgentHubWorkspace
              key={`hub-${activeAuthOwnerKey}`}
              agentMode={agentMode}
              onChangeAgentMode={setAgentMode}
              domains={domains}
              domainId={selectedDomainId}
              domainName={domainName}
              version={selectedVersion}
              bundle={bundleData?.bundle ?? null}
              chatInitialPrompt={chatInitialPrompt}
              onClearChatInitialPrompt={() => setChatInitialPrompt('')}
              qaPrefill={qaPrefill}
              onConsumeQaPrefill={() => setQaPrefill(null)}
              builderPrefill={builderPrefill}
              onConsumeBuilderPrefill={() => setBuilderPrefill(null)}
              legacyBuilderPrefill={legacyBuilderPrefill}
              onConsumeLegacyBuilderPrefill={() => setLegacyBuilderPrefill(null)}
              onBridgeQaToBuilder={(opts) => {
                setLegacyBuilderPrefill({
                  mode: 'incremental',
                  domainId: opts.domainId,
                  baselineVersion: opts.baselineVersion,
                  prompt: opts.prefillPrompt,
                });
                setAgentMode('builder');
              }}
              onRedirectToQa={handleRedirectToQa}
              onRedirectToBuilder={handleRedirectToBuilder}
              onViewModuleInPanorama={handleViewModuleInPanorama}
              onLocateInAtlas={(code, targetDomainId, targetVersion) => {
                setStageFilter('all');
                const nextDomainId = targetDomainId || selectedDomainId;
                const targetDom = domains.find((d) => d.id === nextDomainId);
                const nextVersion =
                  targetVersion && targetDom?.release_versions.includes(targetVersion)
                    ? targetVersion
                    : targetDom?.head_version || selectedVersion;
                if (nextDomainId && nextDomainId !== selectedDomainId) {
                  pendingSelectedCodeRef.current = code;
                  setSelectedDomainId(nextDomainId);
                  if (nextVersion) setSelectedVersion(nextVersion);
                } else {
                  if (nextVersion && nextVersion !== selectedVersion) {
                    setSelectedVersion(nextVersion);
                  }
                  setSelectedCode(code);
                }
                setActiveNav('atlas');
              }}
              onDraftImported={async (draftId) => {
                await refreshReleasesCollections(selectedDomainId);
                setSelectedDraftId(draftId);
              }}
              onOpenSubmittedDraft={async (opts) => {
                const isPublishedDomain = domains.some((d) => d.id === opts.domainId);
                if (isPublishedDomain) {
                  if (opts.domainId !== selectedDomainId) {
                    const dom = domains.find((d) => d.id === opts.domainId);
                    setSelectedDomainId(opts.domainId);
                    if (dom) setSelectedVersion(dom.head_version);
                  } else {
                    await refreshReleasesCollections(opts.domainId);
                  }
                  setSelectedDraftId(opts.draftId);
                }
                setExternalDraftTarget(opts);
                setActiveNav('releases');
              }}
            />
          </LazyWorkspaceBoundary>
        )}

        {activeNav === 'releases' && (
          <>
            <DomainContextBar
              domains={domains}
              selectedDomainId={selectedDomainId}
              selectedVersion={selectedVersion}
              onSelectDomain={handleSelectDomain}
              onSelectVersion={setSelectedVersion}
            />
            <LazyWorkspaceBoundary
              label="正在加载变更与发版中心…"
              resetKey={`releases-${selectedDomainId}`}
            >
              <LazyReviewReleaseCenter
                domainId={selectedDomainId}
                domainName={domainName}
                headVersion={headVersion}
                selectedVersion={selectedVersion}
                drafts={drafts}
                proposals={proposals}
                releasesData={releasesData}
                loading={releasesLoading}
                selectedDraftId={selectedDraftId}
                onSelectDraftId={(id) => setSelectedDraftId(id)}
                onLocateNode={(code) => {
                  setSelectedCode(code);
                  setActiveNav('atlas');
                }}
                onOpenQaPaths={() => {
                  const prompts = buildQaStarterPrompts({
                    selectedScopes: selectedDomainId
                      ? [{ domain_id: selectedDomainId, version: selectedVersion }]
                      : [],
                    domains,
                    domainId: selectedDomainId,
                    fallbackDomainName: domainName,
                  });
                  setAgentMode('qa');
                  setChatInitialPrompt(prompts[0] ?? '');
                  setActiveNav('chat');
                }}
                onOpenAtlasDomain={(targetDomainId) => {
                  const targetDomain = domains.find((d) => d.id === targetDomainId);
                  if (!targetDomain) return;
                  setSelectedDomainId(targetDomain.id);
                  setSelectedVersion(targetDomain.head_version);
                  setSelectedCode('');
                  setActiveNav('atlas');
                }}
                onPreviewDiffInAtlas={(title, previewBundle, entries) => {
                  setDiffPreview({
                    domainId: selectedDomainId,
                    title,
                    bundle: previewBundle,
                    entries,
                  });
                  if (entries[0]?.code) setSelectedCode(entries[0].code);
                  setActiveNav('atlas');
                }}
                onDraftImported={handleDraftImported}
                onDraftsChanged={() => refreshReleasesCollections(selectedDomainId)}
                onReleaseSucceeded={handleReleaseSucceeded}
                externalDraftTarget={externalDraftTarget}
                onConsumeExternalDraftTarget={() => setExternalDraftTarget(null)}
                onBackToBuilderSession={(sessionId) => {
                  setLegacyBuilderPrefill({ openSessionId: sessionId });
                  setAgentMode('builder');
                  setActiveNav('chat');
                }}
                onOpenBuilderFromProposal={handleOpenBuilderFromProposal}
              />
            </LazyWorkspaceBoundary>
          </>
        )}
      </main>

      {/* Slide-over Drawers from Atlas Toolbar */}
      {gapDrawerOpen && (
        <LazyWorkspaceBoundary fallback={null} resetKey={`gap-${selectedDomainId}`}>
          <LazyGapDrawer
            open={gapDrawerOpen}
            domainId={selectedDomainId}
            domainName={domainName}
            gaps={gaps}
            loading={gapsLoading}
            onClose={() => setGapDrawerOpen(false)}
            onLocateNode={(code) => {
              setSelectedCode(code);
              setActiveNav('atlas');
            }}
            onConvertGapToProposal={handleConvertGapToProposal}
            onGapsChanged={() => refreshAfterGapChange(selectedDomainId)}
          />
        </LazyWorkspaceBoundary>
      )}

      <AppGovernanceModals
        domainName={domainName}
        selectedVersion={selectedVersion}
        rulesDrawerOpen={rulesDrawerOpen}
        rulesData={rulesData}
        rulesLoading={rulesLoading}
        rulesError={rulesError}
        onCloseRulesDrawer={() => setRulesDrawerOpen(false)}
        proposalDraft={proposalDraft}
        proposalBusy={proposalBusy}
        proposalError={proposalError}
        onChangeProposalDraft={setProposalDraft}
        onCloseProposalModal={() => setProposalDraft(null)}
        onSubmitProposal={handleSubmitProposal}
      />
      {accountModalOpen && authState?.user && (
        <AccountAndTeamModal
          user={authState.user}
          onClose={() => setAccountModalOpen(false)}
          onLoggedOut={() => {
            setAccountModalOpen(false);
            resetAgentRunManagerState();
            setActiveStorageOwner(null);
            resetWorkspaceData();
            setAuthState({
              auth_enabled: true,
              authenticated: false,
              has_users: true,
              invite_required: authState.invite_required,
              user: null,
            });
          }}
        />
      )}
    </div>
  );
};

export default App;
