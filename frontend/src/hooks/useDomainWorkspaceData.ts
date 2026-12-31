import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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

const isPendingDraft = (d: DraftSummary) =>
  d.status === 'draft_for_audit' || d.status === 'needs_rebase';
const isPendingProposal = (p: ChangeProposal) =>
  p.status === 'open' || p.status === 'linked_draft';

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
  const [releasesLoading, setReleasesLoading] = useState(false);
  const [releasesLoadedDomain, setReleasesLoadedDomain] = useState<string | null>(null);
  const [pendingSyncedDomain, setPendingSyncedDomain] = useState<string | null>(null);

  const loadedBundleKeyRef = useRef<string | null>(null);
  const inflightBundleKeyRef = useRef<string | null>(null);
  const bundleCacheRef = useRef(new Map<string, BundleResponse>());
  const loadedGapsDomainRef = useRef<string | null>(null);
  const inflightGapsDomainRef = useRef<string | null>(null);
  const loadedReleasesDomainRef = useRef<string | null>(null);
  const inflightReleasesDomainRef = useRef<string | null>(null);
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
    inflightBundleKeyRef.current = null;
    bundleCacheRef.current.clear();
    loadedGapsDomainRef.current = null;
    inflightGapsDomainRef.current = null;
    loadedReleasesDomainRef.current = null;
    inflightReleasesDomainRef.current = null;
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
    setReleasesLoading(false);
    setReleasesLoadedDomain(null);
    setPendingSyncedDomain(null);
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
    inflightGapsDomainRef.current = domainId;
    setGapsLoading(true);
    try {
      const gapsRes = await apiClient.getGaps(domainId);
      if (gapsReqIdRef.current !== reqId) return;
      setGaps(gapsRes.gaps ?? []);
      loadedGapsDomainRef.current = domainId;
    } catch {
      // Keep individual view resilient
    } finally {
      if (gapsReqIdRef.current === reqId) {
        inflightGapsDomainRef.current = null;
        setGapsLoading(false);
      }
    }
  }, []);

  const refreshPendingQueueCounts = useCallback(async (domainId: string) => {
    if (!domainId) return;
    const reqId = ++releasesReqIdRef.current;
    try {
      const [proposalsRes, draftsRes] = await Promise.all([
        apiClient.getProposals(domainId),
        apiClient.getDrafts(domainId),
      ]);
      if (releasesReqIdRef.current !== reqId) return;
      const nextProposals = proposalsRes.proposals ?? [];
      const nextDrafts = draftsRes.drafts ?? [];
      setProposals(nextProposals);
      setDrafts(nextDrafts);
      setPendingSyncedDomain(domainId);
      const nextPending =
        nextProposals.filter(isPendingProposal).length +
        nextDrafts.filter(isPendingDraft).length;
      setDomains((prev) =>
        prev.map((d) =>
          d.id === domainId ? { ...d, pending_release_count: nextPending } : d,
        ),
      );
    } catch {
      // Keep individual view resilient
    }
  }, []);

  const refreshReleasesCollections = useCallback(async (domainId: string) => {
    if (!domainId) return;
    const reqId = ++releasesReqIdRef.current;
    inflightReleasesDomainRef.current = domainId;
    setReleasesLoading(true);
    try {
      const [proposalsRes, draftsRes, releasesRes] = await Promise.all([
        apiClient.getProposals(domainId),
        apiClient.getDrafts(domainId),
        apiClient.getReleases(domainId),
      ]);
      if (releasesReqIdRef.current !== reqId) return;
      const nextProposals = proposalsRes.proposals ?? [];
      const nextDrafts = draftsRes.drafts ?? [];
      setProposals(nextProposals);
      setDrafts(nextDrafts);
      setReleasesData(releasesRes);
      loadedReleasesDomainRef.current = domainId;
      setReleasesLoadedDomain(domainId);
      setPendingSyncedDomain(domainId);
      const nextPending =
        nextProposals.filter(isPendingProposal).length +
        nextDrafts.filter(isPendingDraft).length;
      setDomains((prev) =>
        prev.map((d) =>
          d.id === domainId ? { ...d, pending_release_count: nextPending } : d,
        ),
      );
    } catch {
      // Keep individual view resilient
    } finally {
      if (releasesReqIdRef.current === reqId) {
        inflightReleasesDomainRef.current = null;
        setReleasesLoading(false);
      }
    }
  }, []);

  // GapDrawer actions (e.g. cascade_close_proposal) may mutate proposals: invalidate releases cache & sync counts.
  const refreshAfterGapChange = useCallback(
    async (domainId: string) => {
      if (!domainId) return;
      loadedReleasesDomainRef.current = null;
      inflightReleasesDomainRef.current = null;
      setReleasesLoadedDomain(null);
      await Promise.all([
        refreshGaps(domainId),
        refreshPendingQueueCounts(domainId),
      ]);
    },
    [refreshGaps, refreshPendingQueueCounts],
  );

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
    const cached = bundleCacheRef.current.get(key);
    if (cached) {
      // This request supersedes any older in-flight version request. Clear its
      // marker so a later switch back can issue a fresh request if needed.
      inflightBundleKeyRef.current = null;
      setBundleData(cached);
      loadedBundleKeyRef.current = key;
      setBundleLoading(false);
      setBundleError(null);
      return;
    }
    inflightBundleKeyRef.current = key;
    setBundleLoading(true);
    setBundleError(null);
    try {
      const res = await apiClient.getDomainBundle(domainId, version);
      if (bundleReqIdRef.current !== reqId) return;
      setBundleData(res);
      bundleCacheRef.current.set(key, res);
      loadedBundleKeyRef.current = key;
    } catch (err) {
      if (bundleReqIdRef.current !== reqId) return;
      setBundleError(err instanceof Error ? err.message : '加载本体包失败');
    } finally {
      if (bundleReqIdRef.current === reqId) {
        inflightBundleKeyRef.current = null;
        setBundleLoading(false);
      }
    }
  }, []);

  // Reset per-domain cached collections & invalidate in-flight requests on domain switch.
  useEffect(() => {
    if (!selectedDomainId) return;
    if (prevDomainIdRef.current && prevDomainIdRef.current !== selectedDomainId) {
      bundleReqIdRef.current += 1;
      gapsReqIdRef.current += 1;
      releasesReqIdRef.current += 1;
      loadedBundleKeyRef.current = null;
      inflightBundleKeyRef.current = null;
      loadedGapsDomainRef.current = null;
      inflightGapsDomainRef.current = null;
      loadedReleasesDomainRef.current = null;
      inflightReleasesDomainRef.current = null;
      setBundleData(null);
      setBundleLoading(false);
      setBundleError(null);
      setGaps([]);
      setGapsLoading(false);
      setProposals([]);
      setDrafts([]);
      setReleasesData(null);
      setReleasesLoading(false);
      setReleasesLoadedDomain(null);
      setPendingSyncedDomain(null);
    }
    prevDomainIdRef.current = selectedDomainId;
    onDomainResetRef.current?.();
  }, [selectedDomainId]);

  // Start the bundle request during the panorama so Atlas can render without a
  // second network round trip after navigation. The cache retains bundles when
  // switching domains or versions during the same authenticated session.
  useEffect(() => {
    if (!canLoad || !selectedDomainId || !selectedVersion) return;
    const needsBundle =
      activeNav === 'panorama' || activeNav === 'atlas' || activeNav === 'chat';
    if (!needsBundle) return;
    const key = `${selectedDomainId}@${selectedVersion}`;
    if (loadedBundleKeyRef.current === key || inflightBundleKeyRef.current === key) return;
    void refreshBundle(selectedDomainId, selectedVersion);
  }, [canLoad, activeNav, selectedDomainId, selectedVersion, refreshBundle]);

  // Lazy-fetch gaps only when Atlas or GapDrawer is active.
  useEffect(() => {
    if (!canLoad || !selectedDomainId) return;
    const needsGaps = activeNav === 'atlas' || gapDrawerOpen;
    if (!needsGaps) return;
    if (
      loadedGapsDomainRef.current === selectedDomainId ||
      inflightGapsDomainRef.current === selectedDomainId
    ) {
      return;
    }
    void refreshGaps(selectedDomainId);
  }, [canLoad, activeNav, gapDrawerOpen, selectedDomainId, refreshGaps]);

  // Lazy-fetch proposals, drafts, and git releases only when Release Center is active.
  useEffect(() => {
    if (!canLoad || !selectedDomainId || activeNav !== 'releases') return;
    if (
      loadedReleasesDomainRef.current === selectedDomainId ||
      inflightReleasesDomainRef.current === selectedDomainId
    ) {
      return;
    }
    void refreshReleasesCollections(selectedDomainId);
  }, [canLoad, activeNav, selectedDomainId, refreshReleasesCollections]);

  const pendingReleaseCount = useMemo(() => {
    if (!selectedDomainId) return 0;
    if (pendingSyncedDomain === selectedDomainId) {
      return (
        drafts.filter(isPendingDraft).length +
        proposals.filter(isPendingProposal).length
      );
    }
    const currentDomain = domains.find((d) => d.id === selectedDomainId);
    return currentDomain?.pending_release_count ?? 0;
  }, [selectedDomainId, pendingSyncedDomain, drafts, proposals, domains]);

  const isReleasesLoading =
    releasesLoading ||
    (activeNav === 'releases' &&
      Boolean(selectedDomainId) &&
      releasesLoadedDomain !== selectedDomainId);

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
    releasesLoading: isReleasesLoading,
    pendingReleaseCount,
    refreshContext,
    refreshGaps,
    refreshAfterGapChange,
    refreshReleasesCollections,
    refreshDomainCollections,
    refreshBundle,
    resetWorkspaceData,
  };
}
