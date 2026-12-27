import { useEffect } from 'react';
import { apiClient } from '../../api/client';
import { setBuilderViewState } from '../../state/agentRunManager';
import type {
  AtlasModuleId,
  BuilderPrefillRequest,
  DomainInfo,
  ExtractionMode,
  ExtractionSessionDetail,
} from '../../types/ontology';
import type { LegacyBuilderBridgeRequest } from './builderTargetHelpers';

interface UseBuilderSessionPrefillArgs {
  domains: DomainInfo[];
  currentDomainId: string;
  prefillRequest?: BuilderPrefillRequest | null;
  onConsumePrefillRequest?: () => void;
  legacyPrefillRequest?: LegacyBuilderBridgeRequest | null;
  onConsumeLegacyPrefillRequest?: () => void;
  skipInitialAutoSelectRef: React.MutableRefObject<boolean>;
  setActiveSession: (sess: ExtractionSessionDetail | null) => void;
  setErrorBanner: (msg: string | null) => void;
  setSubmitConflict: (v: null) => void;
  setUploadNotice: (v: string | null) => void;
  setDraftMode: (mode: ExtractionMode) => void;
  setDraftDomainId: (id: string) => void;
  setDraftBaselineVersion: (ver: string) => void;
  setDraftColdDomainId: (id: string) => void;
  setDraftColdDomainName: (name: string) => void;
  setDraftTargetModuleIds: (mods: AtlasModuleId[]) => void;
  setInput: (val: string) => void;
  syncFormWithSession: (sess: ExtractionSessionDetail) => void;
}

export function useBuilderSessionPrefill({
  domains,
  currentDomainId,
  prefillRequest,
  onConsumePrefillRequest,
  legacyPrefillRequest,
  onConsumeLegacyPrefillRequest,
  skipInitialAutoSelectRef,
  setActiveSession,
  setErrorBanner,
  setSubmitConflict,
  setUploadNotice,
  setDraftMode,
  setDraftDomainId,
  setDraftBaselineVersion,
  setDraftColdDomainId,
  setDraftColdDomainName,
  setDraftTargetModuleIds,
  setInput,
  syncFormWithSession,
}: UseBuilderSessionPrefillArgs): void {
  // V1 Panorama / Atlas / QA prefill (BuilderPrefillRequest)
  useEffect(() => {
    if (!prefillRequest) return;
    if (prefillRequest.domain_id && domains.length === 0) return;
    skipInitialAutoSelectRef.current = true;
    setActiveSession(null);
    setBuilderViewState({ activeSessionId: null });
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    const nextMods: AtlasModuleId[] =
      prefillRequest.target_module_ids && prefillRequest.target_module_ids.length > 0
        ? prefillRequest.target_module_ids
        : [prefillRequest.target_module_id];
    setDraftTargetModuleIds(nextMods);
    const matchedDom = prefillRequest.domain_id
      ? domains.find((d) => d.id === prefillRequest.domain_id)
      : undefined;
    if (matchedDom) {
      setDraftMode('incremental');
      setDraftDomainId(matchedDom.id);
      setDraftBaselineVersion(matchedDom.head_version);
      setDraftColdDomainId('');
      setDraftColdDomainName('');
    } else if (prefillRequest.domain_id || prefillRequest.domain_name) {
      setDraftMode('cold_start');
      setDraftColdDomainId(prefillRequest.domain_id || '');
      setDraftColdDomainName(prefillRequest.domain_name || '');
    } else {
      setDraftMode('cold_start');
      setDraftColdDomainId('');
      setDraftColdDomainName('');
    }
    if (prefillRequest.topic) setInput(prefillRequest.topic);
    onConsumePrefillRequest?.();
  }, [
    prefillRequest,
    domains,
    onConsumePrefillRequest,
    setActiveSession,
    setDraftBaselineVersion,
    setDraftColdDomainId,
    setDraftColdDomainName,
    setDraftDomainId,
    setDraftMode,
    setDraftTargetModuleIds,
    setErrorBanner,
    setInput,
    setSubmitConflict,
    setUploadNotice,
    skipInitialAutoSelectRef,
  ]);

  // Legacy bridge & Releases "回到原建本体对话"
  useEffect(() => {
    if (!legacyPrefillRequest) return;
    skipInitialAutoSelectRef.current = true;
    if (legacyPrefillRequest.openSessionId) {
      const targetSid = legacyPrefillRequest.openSessionId;
      onConsumeLegacyPrefillRequest?.();
      apiClient
        .getExtractionSession(targetSid)
        .then((res) => {
          setActiveSession(res.session);
          syncFormWithSession(res.session);
          setErrorBanner(null);
          setSubmitConflict(null);
        })
        .catch((err: unknown) => {
          setErrorBanner(err instanceof Error ? err.message : '加载原建本体对话失败');
        });
      return;
    }
    setActiveSession(null);
    setErrorBanner(null);
    setSubmitConflict(null);
    setUploadNotice(null);
    const nextMode = legacyPrefillRequest.mode ?? 'incremental';
    setDraftMode(nextMode);
    if (nextMode === 'incremental') {
      const dom =
        domains.find((d) => d.id === legacyPrefillRequest.domainId) ??
        domains.find((d) => d.id === currentDomainId) ??
        domains[0];
      if (dom) {
        setDraftDomainId(dom.id);
        setDraftBaselineVersion(
          legacyPrefillRequest.baselineVersion &&
            dom.release_versions.includes(legacyPrefillRequest.baselineVersion)
            ? legacyPrefillRequest.baselineVersion
            : dom.head_version,
        );
      }
    } else {
      setDraftColdDomainId('');
      setDraftColdDomainName('');
    }
    if (legacyPrefillRequest.prompt) setInput(legacyPrefillRequest.prompt);
    onConsumeLegacyPrefillRequest?.();
  }, [
    legacyPrefillRequest,
    domains,
    currentDomainId,
    onConsumeLegacyPrefillRequest,
    setActiveSession,
    setDraftBaselineVersion,
    setDraftColdDomainId,
    setDraftColdDomainName,
    setDraftDomainId,
    setDraftMode,
    setErrorBanner,
    setInput,
    setSubmitConflict,
    setUploadNotice,
    skipInitialAutoSelectRef,
    syncFormWithSession,
  ]);
}
