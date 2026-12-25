import { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient } from '../api/client';
import type { NavTabId } from '../components/DomainShell';
import type {
  BundleResponse,
  ChangeProposal,
  DomainInfo,
  DraftSummary,
  GapCandidate,
  ReleasesResponse,
} from '../types/ontology';

interface UseDomainWorkspaceDataParams {
  canLoad: boolean;
  activeNav: NavTabId;
  gapDrawerOpen: boolean;
  onDomainReset?: () => void;
}

export function useDomainWorkspaceData({
  canLoad,
  activeNav,
  gapDrawerOpen,
  onDomainReset,
}: UseDomainWorkspaceDataParams) {
  const [domains, setDomains] = useState<DomainInfo[]>([]);
  const [selectedDomainId, setSelectedDomainId] = useState<string>(() => {
    if (typeof window === 'undefined') return '';
    return (new URLSearchParams(window.location.search).get('domain') || '').trim();
  });
  const [selectedVersion, setSelectedVersion] = useState<string>('');
  const [contextError, setContextError] = useState<string | null>(null);

  const [bundleData, setBundleData] = useState<BundleResponse | null>(null);
  const [bundleLoading, setBundleLoading] = useState(false);
  const [bundleError, setBundleError] = useState<string | null>(null);

  const [gaps, setGaps] = useState<GapCandidate[]>([]);
  const [gapsLoading, setGapsLoading] = useState(false);
  const [proposals, setProposals] = useState<ChangeProposal[]>([]);
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [releasesData, setReleasesData] = useState<ReleasesResponse | null>(null);

  const loadedBundleKeyRef = useRef<string | null>(null);
  const loadedGapsDomainRef = useRef<string | null>(null);
  const loadedReleasesDomainRef = useRef<string | null>(null);
  const bundleReqIdRef = useRef(0);
  const gapsReqIdRef = useRef(0);
  const releasesReqIdRef = useRef(0);
  const prevDomainIdRef = useRef<string>('');
  const onDomainResetRef = useRef(onDomainReset);
  onDomainResetRef.current = onDomainReset;

  const resetWorkspaceData = useCallback(() => {
    bundleReqIdRef.current += 1;
    gapsReqIdRef.current += 1;
    releasesReqIdRef.current += 1;
    loadedBundleKeyRef.current = null;
    loadedGapsDomainRef.current = null;
    loadedReleasesDomainRef.current = null;
    prevDomainIdRef.current = '';
    setDomains([]);
    setSelectedDomainId('');
    setSelectedVersion('');
    setContextError(null);
    setBundleData(null);
    setBundleLoading(false);
    setBundleError(null);
    setGaps([]);
    setGapsLoading(false);
    setProposals([]);
    setDrafts([]);
    setReleasesData(null);
  }, []);

  const refreshContext = useCallback(
    async (preferDomainId?: string, preferVersion?: string) => {
      try {
        const ctx = await apiClient.getContext();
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
        setContextError(err instanceof Error ? err.message : '无法连接 AI4S Ontology 后端服务');
      }
    },
    [selectedDomainId],
  );

  const refreshGaps = useCallback(async (domainId: string) => {
    if (!domainId) return;
    const reqId = ++gapsReqIdRef.current;
    setGapsLoading(true);
    try {
      const gapsRes = await apiClient.getGaps(domainId);
      if (gapsReqIdRef.current !== reqId) return;
      setGaps(gapsRes.gaps ?? []);
      loadedGapsDomainRef.current = domainId;
    } catch {
      // Keep individual view resilient
    } finally {
      if (gapsReqIdRef.current === reqId) setGapsLoading(false);
    }
  }, []);

  const refreshReleasesCollections = useCallback(async (domainId: string) => {
    if (!domainId) return;
    const reqId = ++releasesReqIdRef.current;
    try {
      const [proposalsRes, draftsRes, releasesRes] = await Promise.all([
        apiClient.getProposals(domainId),
        apiClient.getDrafts(domainId),
        apiClient.getReleases(domainId),
      ]);
      if (releasesReqIdRef.current !== reqId) return;
      setProposals(proposalsRes.proposals ?? []);
      setDrafts(draftsRes.drafts ?? []);
      setReleasesData(releasesRes);
      loadedReleasesDomainRef.current = domainId;
    } catch {
      // Keep individual view resilient
    }
  }, []);

  const refreshDomainCollections = useCallback(
    async (domainId: string) => {
      if (!domainId) return;
      await Promise.all([
        refreshGaps(domainId),
        refreshReleasesCollections(domainId),
      ]);
    },
    [refreshGaps, refreshReleasesCollections],
  );

  const refreshBundle = useCallback(async (domainId: string, version: string) => {
    if (!domainId || !version) return;
    const reqId = ++bundleReqIdRef.current;
    const key = `${domainId}@${version}`;
    setBundleLoading(true);
    setBundleError(null);
    try {
      const res = await apiClient.getDomainBundle(domainId, version);
      if (bundleReqIdRef.current !== reqId) return;
      setBundleData(res);
      loadedBundleKeyRef.current = key;
    } catch (err) {
      if (bundleReqIdRef.current !== reqId) return;
      setBundleError(err instanceof Error ? err.message : '加载本体包失败');
    } finally {
      if (bundleReqIdRef.current === reqId) setBundleLoading(false);
    }
  }, []);

  // Reset per-domain cached collections whenever the selected domain changes.
  useEffect(() => {
    if (!selectedDomainId) return;
    if (prevDomainIdRef.current && prevDomainIdRef.current !== selectedDomainId) {
      loadedBundleKeyRef.current = null;
      loadedGapsDomainRef.current = null;
      loadedReleasesDomainRef.current = null;
      setBundleData(null);
      setGaps([]);
      setProposals([]);
      setDrafts([]);
      setReleasesData(null);
    }
    prevDomainIdRef.current = selectedDomainId;
    onDomainResetRef.current?.();
  }, [selectedDomainId]);

  // Lazy-fetch domain bundle only when entering Atlas or Agent workspace.
  useEffect(() => {
    if (!canLoad || !selectedDomainId || !selectedVersion) return;
    const needsBundle = activeNav === 'atlas' || activeNav === 'chat';
    if (!needsBundle) return;
    const key = `${selectedDomainId}@${selectedVersion}`;
    if (loadedBundleKeyRef.current === key) return;
    void refreshBundle(selectedDomainId, selectedVersion);
  }, [canLoad, activeNav, selectedDomainId, selectedVersion, refreshBundle]);

  // Lazy-fetch gaps only when Atlas or GapDrawer is active.
  useEffect(() => {
    if (!canLoad || !selectedDomainId) return;
    const needsGaps = activeNav === 'atlas' || gapDrawerOpen;
    if (!needsGaps) return;
    if (loadedGapsDomainRef.current === selectedDomainId) return;
    void refreshGaps(selectedDomainId);
  }, [canLoad, activeNav, gapDrawerOpen, selectedDomainId, refreshGaps]);

  // Lazy-fetch proposals, drafts, and git releases only when Release Center is active.
  useEffect(() => {
    if (!canLoad || !selectedDomainId || activeNav !== 'releases') return;
    if (loadedReleasesDomainRef.current === selectedDomainId) return;
    void refreshReleasesCollections(selectedDomainId);
  }, [canLoad, activeNav, selectedDomainId, refreshReleasesCollections]);

  return {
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
    refreshContext,
    refreshGaps,
    refreshReleasesCollections,
    refreshDomainCollections,
    refreshBundle,
    resetWorkspaceData,
  };
}
