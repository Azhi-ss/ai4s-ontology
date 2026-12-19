import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient } from './api/client';
import { AgentHubWorkspace } from './components/AgentHubWorkspace';
import { AtlasCanvas } from './components/AtlasCanvas';
import { DomainShell, type NavTabId } from './components/DomainShell';
import { GapDrawer, isActionableGap } from './components/GapDrawer';
import type { LegacyBuilderBridgeRequest } from './components/OntologyBuilderWorkspace';
import { ReviewReleaseCenter } from './components/ReviewReleaseCenter';
import { TopLayerPanorama } from './components/TopLayerPanorama';
import { buildQaStarterPrompts } from './components/chat/ChatSettingsAndSidebar';
import type {
  ActorInfo,
  AgentModeId,
  AtlasModuleFilterId,
  AtlasModuleId,
  BuilderPrefillRequest,
  BundleResponse,
  ChangeProposal,
  DomainInfo,
  DomainRulesResponse,
  DraftDetailResponse,
  DraftSummary,
  GapCandidate,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  QaModuleRedirectSpec,
  QaPrefillRequest,
  ReleasesResponse,
  StageFilterId,
  UnifiedTermItem,
} from './types/ontology';

const makeReqId = (prefix: string) =>
  `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;

interface ProposalDraftState {
  target_code: string | null;
  stage: ProcessStageId | null;
  gap_id: string | null;
  title: string;
  rationale: string;
  proposed_change_text: string;
}

export const App: React.FC = () => {
  const [actor, setActor] = useState<ActorInfo | string>('领域负责人');
  const [dataDirName, setDataDirName] = useState('ontology-workbench-data');
  const [domains, setDomains] = useState<DomainInfo[]>([]);
  const [selectedDomainId, setSelectedDomainId] = useState<string>(() => {
    if (typeof window === 'undefined') return '';
    return (new URLSearchParams(window.location.search).get('domain') || '').trim();
  });
  const [selectedVersion, setSelectedVersion] = useState<string>('');
  const [contextError, setContextError] = useState<string | null>(null);

  const [activeNav, setActiveNav] = useState<NavTabId>(() => {
    if (typeof window === 'undefined') return 'panorama';
    const params = new URLSearchParams(window.location.search);
    return params.get('tab') === 'atlas' ? 'atlas' : 'panorama';
  });
  const [agentMode, setAgentMode] = useState<AgentModeId>('qa');
  const [builderPrefill, setBuilderPrefill] = useState<BuilderPrefillRequest | null>(null);
  const [legacyBuilderPrefill, setLegacyBuilderPrefill] = useState<LegacyBuilderBridgeRequest | null>(null);
  const [qaPrefill, setQaPrefill] = useState<QaPrefillRequest | null>(null);
  const [panoramaHighlightModule, setPanoramaHighlightModule] = useState<AtlasModuleId | null>(null);
  const [atlasModuleFilter, setAtlasModuleFilter] = useState<AtlasModuleFilterId>('all');
  const [externalDraftTarget, setExternalDraftTarget] = useState<{
    domainId: string;
    domainName: string;
    headVersion: string;
    draftId: string;
  } | null>(null);

  const [stageFilter, setStageFilter] = useState<StageFilterId>('all');
  const [selectedCode, setSelectedCode] = useState<string | null>(null);

  // Domain Bundle
  const [bundleData, setBundleData] = useState<BundleResponse | null>(null);
  const [bundleLoading, setBundleLoading] = useState(false);
  const [bundleError, setBundleError] = useState<string | null>(null);

  // Domain Governance Collections
  const [gaps, setGaps] = useState<GapCandidate[]>([]);
  const [gapsLoading, setGapsLoading] = useState(false);
  const [proposals, setProposals] = useState<ChangeProposal[]>([]);
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [releasesData, setReleasesData] = useState<ReleasesResponse | null>(null);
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

  const refreshContext = useCallback(
    async (preferDomainId?: string, preferVersion?: string) => {
      try {
        const ctx = await apiClient.getContext();
        setActor(ctx.actor);
        setDataDirName(ctx.data_dir_name);
        setDomains(ctx.domains);
        setContextError(null);

        if (ctx.domains.length > 0) {
          const targetDom =
            ctx.domains.find((d) => d.id === (preferDomainId || selectedDomainId)) ??
            ctx.domains[0];
          setSelectedDomainId(targetDom.id);
          setSelectedVersion((prevVer) => {
            if (preferVersion && targetDom.release_versions.includes(preferVersion)) {
              return preferVersion;
            }
            if (
              preferDomainId === undefined &&
              prevVer &&
              targetDom.release_versions.includes(prevVer)
            ) {
              return prevVer;
            }
            return targetDom.head_version;
          });
        }
      } catch (err) {
        setContextError(err instanceof Error ? err.message : '无法连接本体工作台后端服务');
      }
    },
    [selectedDomainId],
  );

  const refreshDomainCollections = useCallback(async (domainId: string) => {
    if (!domainId) return;
    setGapsLoading(true);
    try {
      const [gapsRes, proposalsRes, draftsRes, releasesRes] = await Promise.all([
        apiClient.getGaps(domainId),
        apiClient.getProposals(domainId),
        apiClient.getDrafts(domainId),
        apiClient.getReleases(domainId),
      ]);
      setGaps(gapsRes.gaps ?? []);
      setProposals(proposalsRes.proposals ?? []);
      setDrafts(draftsRes.drafts ?? []);
      setReleasesData(releasesRes);
    } catch {
      // Keep individual view resilient
    } finally {
      setGapsLoading(false);
    }
  }, []);

  const refreshBundle = useCallback(async (domainId: string, version: string) => {
    if (!domainId || !version) return;
    setBundleLoading(true);
    setBundleError(null);
    try {
      const res = await apiClient.getDomainBundle(domainId, version);
      setBundleData(res);
    } catch (err) {
      setBundleError(err instanceof Error ? err.message : '加载本体包失败');
    } finally {
      setBundleLoading(false);
    }
  }, []);

  useEffect(() => {
    const preferDomain =
      typeof window !== 'undefined'
        ? new URLSearchParams(window.location.search).get('domain') || undefined
        : undefined;
    void refreshContext(preferDomain);
  }, []);

  useEffect(() => {
    if (!selectedDomainId) return;
    const preservedCode = pendingSelectedCodeRef.current;
    pendingSelectedCodeRef.current = null;
    setSelectedCode(preservedCode);
    setSelectedDraftId(null);
    setDiffPreview(null);
    void refreshDomainCollections(selectedDomainId);
  }, [selectedDomainId, refreshDomainCollections]);

  useEffect(() => {
    if (!selectedDomainId || !selectedVersion) return;
    void refreshBundle(selectedDomainId, selectedVersion);
  }, [selectedDomainId, selectedVersion, refreshBundle]);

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

  const handleOpenAtlasFromPanorama = (domainId: string, moduleId: AtlasModuleId) => {
    const dom = domains.find((d) => d.id === domainId);
    setStageFilter('all');
    setSelectedDomainId(domainId);
    if (dom) setSelectedVersion(dom.head_version);
    setAtlasModuleFilter(moduleId);
    setActiveNav('atlas');
  };

  const handleOpenQaFromPanorama = (domainId: string, moduleId: AtlasModuleId) => {
    const dom = domains.find((d) => d.id === domainId);
    setSelectedDomainId(domainId);
    if (dom) setSelectedVersion(dom.head_version);
    setQaPrefill({ request_id: makeReqId('qa-pano'), domain_id: domainId, module_id: moduleId, prefer_existing_session: true, source: 'panorama' });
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
    setBuilderPrefill({ request_id: makeReqId('bld-pano'), target_module_id: moduleId, domain_id: domainId || undefined, source: 'panorama' });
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
    setQaPrefill({ request_id: makeReqId('qa-redir'), domain_id: spec.domain_id, module_id: spec.target_module_id, question: spec.question, prefer_existing_session: true, source: 'qa-redirect' });
    setAgentMode('qa');
    setActiveNav('chat');
  };

  const handleRedirectToBuilder = (spec: QaModuleRedirectSpec) => {
    setBuilderPrefill({ request_id: makeReqId('bld-redir'), domain_id: spec.domain_id, domain_name: spec.domain_name, target_module_id: spec.target_module_id, topic: spec.question, source: 'qa-redirect' });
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
    setProposalError(null);
    setProposalDraft({
      target_code: term.code,
      stage: stages[0] ?? null,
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
      gap_id: gap.gap_id,
      title: `补全缺口：${gap.summary.slice(0, 48)}`,
      rationale: gap.evidence_detail || gap.summary,
      proposed_change_text: JSON.stringify(
        {
          gap_id: gap.gap_id,
          gap_type: gap.gap_type,
          target_code: gap.target_code ?? null,
        },
        null,
        2,
      ),
    });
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
    await refreshDomainCollections(selectedDomainId);
  };

  const handleReleaseSucceeded = async (newVersion: string) => {
    await refreshContext(selectedDomainId, newVersion);
    setSelectedVersion(newVersion);
    await Promise.all([
      refreshDomainCollections(selectedDomainId),
      refreshBundle(selectedDomainId, newVersion),
    ]);
    setToastMessage(`已批准发版 ${newVersion} 并完成数据仓 Git 打标。`);
  };

  const currentDomain = domains.find((d) => d.id === selectedDomainId);
  const domainName = currentDomain?.display_name ?? selectedDomainId;
  const headVersion = currentDomain?.head_version ?? selectedVersion;

  const pendingDraftCount = drafts.filter(
    (d) => d.status === 'draft_for_audit' || d.status === 'needs_rebase',
  ).length;
  const openProposalCount = proposals.filter((p) => p.status === 'open').length;
  const actionableGapCount = gaps.filter(isActionableGap).length;

  return (
    <div className="app-shell">
      <DomainShell
        actor={actor}
        dataDirName={dataDirName}
        domains={domains}
        selectedDomainId={selectedDomainId}
        selectedVersion={selectedVersion}
        activeNav={activeNav}
        pendingReleaseCount={pendingDraftCount + openProposalCount}
        onSelectDomain={handleSelectDomain}
        onSelectVersion={(ver) => setSelectedVersion(ver)}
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
          <AtlasCanvas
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
            atlasModuleFilter={atlasModuleFilter}
            onAtlasModuleFilterChange={setAtlasModuleFilter}
            selectedCode={selectedCode}
            onSelectCode={(code) => setSelectedCode(code)}
            onProposeFromNode={handleProposeFromNode}
            onAskFromNode={(term) => {
              setAgentMode('qa');
              setChatInitialPrompt(
                `解释「${term.name}」(${term.code}) 的本体定义、所属工艺环节、允许关系与文献依据（给出具体引句与 DOI）。`,
              );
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
        )}

        {activeNav === 'chat' && (
          <AgentHubWorkspace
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
              await refreshDomainCollections(selectedDomainId);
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
                  await refreshDomainCollections(opts.domainId);
                }
                setSelectedDraftId(opts.draftId);
              }
              setExternalDraftTarget(opts);
              setActiveNav('releases');
            }}
          />
        )}

        {activeNav === 'releases' && (
          <ReviewReleaseCenter
            domainId={selectedDomainId}
            domainName={domainName}
            headVersion={headVersion}
            selectedVersion={selectedVersion}
            drafts={drafts}
            proposals={proposals}
            releasesData={releasesData}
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
            onDraftsChanged={() => refreshDomainCollections(selectedDomainId)}
            onReleaseSucceeded={handleReleaseSucceeded}
            externalDraftTarget={externalDraftTarget}
            onConsumeExternalDraftTarget={() => setExternalDraftTarget(null)}
            onBackToBuilderSession={(sessionId) => {
              setLegacyBuilderPrefill({ openSessionId: sessionId });
              setAgentMode('builder');
              setActiveNav('chat');
            }}
          />
        )}
      </main>

      {/* Slide-over Drawers from Atlas Toolbar */}
      <GapDrawer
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
        onGapsChanged={() => refreshDomainCollections(selectedDomainId)}
      />

      {rulesDrawerOpen && (
        <div
          className="drawer-backdrop"
          role="presentation"
          onClick={() => setRulesDrawerOpen(false)}
        >
          <div
            className="drawer-panel"
            data-testid="rules-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="领域抽取规则抽屉"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <div>
                <h2 style={{ fontSize: '18px', fontWeight: 700 }}>
                  {domainName} · 抽取规则 (domain-rules.txt)
                </h2>
                <p className="meta-text">绑定发布版：{selectedVersion}</p>
              </div>
              <button type="button" onClick={() => setRulesDrawerOpen(false)}>
                关闭
              </button>
            </div>

            {rulesLoading ? (
              <p className="meta-text">正在读取领域抽取规则…</p>
            ) : rulesError ? (
              <div className="banner banner-error">
                <span>{rulesError}</span>
              </div>
            ) : rulesData ? (
              <div className="stack-md">
                <div className="subtle-region stack-sm">
                  <span className="field-label">领域抽取补充规则正文</span>
                  <pre className="bash-output-pre" style={{ maxHeight: '320px' }}>
                    {rulesData.domain_rules || '（当前版本未配置领域抽取规则）'}
                  </pre>
                </div>
                {rulesData.prompt_preview && (
                  <div className="subtle-region stack-sm">
                    <span className="field-label">插件宿主提示词组装预览</span>
                    <pre className="bash-output-pre" style={{ maxHeight: '260px' }}>
                      {rulesData.prompt_preview}
                    </pre>
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}

      {/* Change Proposal Composer Modal */}
      {proposalDraft && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={() => setProposalDraft(null)}
        >
          <form
            className="modal-card form-grid"
            role="dialog"
            aria-modal="true"
            aria-label="发起变更提案"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleSubmitProposal}
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <h2 style={{ fontSize: '16px', fontWeight: 700 }}>发起变更提案</h2>
              <button type="button" onClick={() => setProposalDraft(null)}>
                取消
              </button>
            </div>

            <div className="row-wrap">
              {proposalDraft.target_code && (
                <span className="tag code-id">目标：{proposalDraft.target_code}</span>
              )}
              {proposalDraft.stage && <span className="tag">环节：{proposalDraft.stage}</span>}
              {proposalDraft.gap_id && (
                <span className="tag tag-warning code-id">
                  缺口：{proposalDraft.gap_id}
                </span>
              )}
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-title-input">
                提案标题 *
              </label>
              <input
                id="proposal-title-input"
                data-testid="proposal-title-input"
                type="text"
                required
                value={proposalDraft.title}
                onChange={(e) =>
                  setProposalDraft({ ...proposalDraft, title: e.target.value })
                }
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-rationale-input">
                修订理由与依据 *
              </label>
              <textarea
                id="proposal-rationale-input"
                data-testid="proposal-rationale-input"
                rows={3}
                required
                value={proposalDraft.rationale}
                onChange={(e) =>
                  setProposalDraft({ ...proposalDraft, rationale: e.target.value })
                }
                placeholder="说明需要补充或修订的定义、关系约束或文献证据"
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-change-input">
                建议变更内容 (JSON)
              </label>
              <textarea
                id="proposal-change-input"
                rows={4}
                value={proposalDraft.proposed_change_text}
                onChange={(e) =>
                  setProposalDraft({
                    ...proposalDraft,
                    proposed_change_text: e.target.value,
                  })
                }
              />
            </div>

            {proposalError && (
              <div className="banner banner-error">
                <span>{proposalError}</span>
              </div>
            )}

            <div className="row-wrap">
              <button
                type="submit"
                className="btn-primary"
                data-testid="btn-submit-proposal"
                disabled={proposalBusy}
              >
                {proposalBusy ? '正在提交…' : '提交变更提案'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default App;
