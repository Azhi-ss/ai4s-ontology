import { useState } from 'react';
import { apiClient } from '../../api/client';
import type {
  AtlasModuleId,
  DraftDetailResponse,
  RebaseConflict,
  ReleaseResponse,
} from '../../types/ontology';
import { parseDependencyConflictError } from '../termHelpers';
import type { DependencyConflictState } from './ReleaseDecisionAndModal';

export const SAMPLE_SUBGRAPH_JSON = JSON.stringify(
  {
    upserts: {
      entity_types: [],
      relation_types: [],
      properties: [],
      parameter_catalog: [],
    },
    deprecate: [],
    explicit_deletes: [],
    sources: [],
  },
  null,
  2,
);

interface UseReleaseCenterActionsArgs {
  domainId: string;
  activeDomainId: string;
  activeDomainName: string;
  activeHeadVersion: string;
  headVersion: string;
  selectedVersion: string;
  effectiveDraftId: string | null;
  hasOverrideCtx: boolean;
  excludedCodes: Set<string>;
  reviewComment: string;
  releaseVersion: string;
  releaseNotes: string;
  setDetail: (d: DraftDetailResponse | null) => void;
  setActionBusy: (v: string | null) => void;
  setActionError: (v: string | null) => void;
  setDependencyConflict: (v: DependencyConflictState | null) => void;
  setRebaseConflicts: (v: RebaseConflict[]) => void;
  setReleaseSuccess: (v: ReleaseResponse | null) => void;
  refreshActiveCollections: (targetDid: string, nextHeadVer?: string) => Promise<void>;
  fetchDetail: (targetDid: string, draftId: string) => Promise<void>;
  handleSelectActiveDraftId: (draftId: string) => void;
  onDraftImported: (detail: DraftDetailResponse) => Promise<void> | void;
  onReleaseSucceeded: (newVersion: string) => Promise<void> | void;
}

export function useReleaseCenterActions(args: UseReleaseCenterActionsArgs) {
  const {
    activeDomainId,
    activeDomainName,
    activeHeadVersion,
    headVersion,
    selectedVersion,
    effectiveDraftId,
    hasOverrideCtx,
    excludedCodes,
    reviewComment,
    releaseVersion,
    releaseNotes,
    setDetail,
    setActionBusy,
    setActionError,
    setDependencyConflict,
    setRebaseConflicts,
    setReleaseSuccess,
    refreshActiveCollections,
    fetchDetail,
    handleSelectActiveDraftId,
    onDraftImported,
    onReleaseSucceeded,
  } = args;

  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importKind, setImportKind] = useState<'json' | 'archive'>('json');
  const [importTitle, setImportTitle] = useState('');
  const [importDesc, setImportDesc] = useState('');
  const [importLabel, setImportLabel] = useState('V0.2');
  const [importMode, setImportMode] = useState<'subgraph_upsert' | 'full_snapshot'>(
    'subgraph_upsert',
  );
  const [jsonText, setJsonText] = useState(SAMPLE_SUBGRAPH_JSON);
  const [archiveFile, setArchiveFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const handleImportJson = async (e: React.FormEvent) => {
    e.preventDefault();
    setImportError(null);
    setImporting(true);
    try {
      const parsed = JSON.parse(jsonText) as Record<string, unknown>;
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('导入的 JSON 必须是对象结构。');
      }
      const rawUpserts =
        parsed.upserts && typeof parsed.upserts === 'object'
          ? (parsed.upserts as Record<string, Array<Record<string, unknown>>>)
          : {
              entity_types: Array.isArray(parsed.entity_types)
                ? (parsed.entity_types as Array<Record<string, unknown>>)
                : [],
              relation_types: Array.isArray(parsed.relation_types)
                ? (parsed.relation_types as Array<Record<string, unknown>>)
                : [],
              properties: Array.isArray(parsed.properties)
                ? (parsed.properties as Array<Record<string, unknown>>)
                : [],
              parameter_catalog: Array.isArray(parsed.parameter_catalog)
                ? (parsed.parameter_catalog as Array<Record<string, unknown>>)
                : [],
            };

      const resolvedTitle =
        importTitle.trim() ||
        (typeof parsed.title === 'string' && parsed.title.trim()) ||
        `${activeDomainName} 议题草稿 (${importMode})`;
      const resolvedDesc =
        importDesc.trim() ||
        (typeof parsed.topic_description === 'string' ? parsed.topic_description : '');
      const resolvedBaseline =
        (typeof parsed.baseline_version === 'string' && parsed.baseline_version.trim()) ||
        activeHeadVersion ||
        selectedVersion;
      const resolvedLabel =
        importLabel.trim() ||
        (typeof parsed.draft_label === 'string' && parsed.draft_label.trim()) ||
        'V0.2';

      const importedDetail = await apiClient.importDraftJson(activeDomainId, {
        draft_id:
          typeof parsed.draft_id === 'string' && parsed.draft_id.trim()
            ? parsed.draft_id.trim()
            : undefined,
        title: resolvedTitle,
        topic_description: resolvedDesc,
        baseline_version: resolvedBaseline,
        draft_label: resolvedLabel,
        import_mode: importMode,
        upserts: rawUpserts,
        deprecate: Array.isArray(parsed.deprecate)
          ? (parsed.deprecate as Array<Record<string, string | null>>)
          : [],
        explicit_deletes: Array.isArray(parsed.explicit_deletes)
          ? (parsed.explicit_deletes as string[])
          : [],
        sources: Array.isArray(parsed.sources)
          ? (parsed.sources as Array<Record<string, unknown>>)
          : [],
        domain_rules: typeof parsed.domain_rules === 'string' ? parsed.domain_rules : null,
      });

      setImportModalOpen(false);
      if (hasOverrideCtx) {
        await refreshActiveCollections(activeDomainId);
        handleSelectActiveDraftId(importedDetail.draft.draft_id);
      } else {
        await onDraftImported(importedDetail);
      }
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入 JSON 草稿失败');
    } finally {
      setImporting(false);
    }
  };

  const handleImportArchive = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!archiveFile) {
      setImportError('请先选择导出包 ZIP 或 JSON 文件。');
      return;
    }
    setImportError(null);
    setImporting(true);
    try {
      const formData = new FormData();
      formData.append('file', archiveFile);
      formData.append('title', importTitle.trim() || archiveFile.name);
      formData.append('import_mode', importMode);
      formData.append('baseline_version', activeHeadVersion || selectedVersion);

      const importedDetail = await apiClient.importDraftArchive(activeDomainId, formData);
      setArchiveFile(null);
      setImportModalOpen(false);
      if (hasOverrideCtx) {
        await refreshActiveCollections(activeDomainId);
        handleSelectActiveDraftId(importedDetail.draft.draft_id);
      } else {
        await onDraftImported(importedDetail);
      }
    } catch (err) {
      setImportError(err instanceof Error ? err.message : '导入归档包失败');
    } finally {
      setImporting(false);
    }
  };

  const handleRebase = async () => {
    if (!effectiveDraftId) return;
    setActionBusy('rebase');
    setActionError(null);
    setRebaseConflicts([]);
    try {
      const res = await apiClient.rebaseDraft(activeDomainId, effectiveDraftId);
      if (!res.success && res.conflicts && res.conflicts.length > 0) {
        setRebaseConflicts(res.conflicts);
        setActionError('自动变基检测到编码字段碰撞，请先解决冲突或调整草稿。');
      } else {
        await refreshActiveCollections(activeDomainId);
        await fetchDetail(activeDomainId, effectiveDraftId);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '自动变基失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleReject = async () => {
    if (!effectiveDraftId) return;
    if (!reviewComment.trim()) {
      setActionError('驳回或批准发版前必须填写审阅意见。');
      return;
    }
    setActionBusy('reject');
    setActionError(null);
    try {
      await apiClient.rejectDraft(activeDomainId, effectiveDraftId, reviewComment.trim());
      await refreshActiveCollections(activeDomainId);
      await fetchDetail(activeDomainId, effectiveDraftId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '驳回草稿失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleApproveRelease = async () => {
    if (!effectiveDraftId) return;
    if (!reviewComment.trim()) {
      setActionError('批准并发版前必须填写审阅意见。');
      return;
    }
    if (!releaseVersion.trim()) {
      setActionError('请填写或选择新正式版本号。');
      return;
    }
    setActionBusy('release');
    setActionError(null);
    setDependencyConflict(null);
    setReleaseSuccess(null);
    try {
      const combinedNotes = releaseNotes.trim()
        ? `${reviewComment.trim()}；${releaseNotes.trim()}`
        : reviewComment.trim();
      const res = await apiClient.releaseDraft(activeDomainId, effectiveDraftId, {
        new_version: releaseVersion.trim(),
        release_notes: combinedNotes,
        excluded_codes: Array.from(excludedCodes),
      });
      setReleaseSuccess(res);
      if (hasOverrideCtx) {
        await refreshActiveCollections(activeDomainId, res.version);
        await onReleaseSucceeded(headVersion);
      } else {
        await onReleaseSucceeded(res.version);
      }
      await fetchDetail(activeDomainId, effectiveDraftId);
    } catch (err) {
      const conflict = parseDependencyConflictError(err, Array.from(excludedCodes));
      if (conflict) {
        setDependencyConflict(conflict);
        return;
      }
      setActionError(err instanceof Error ? err.message : '批准并发版失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleDeprecationDecisions = async (
    decisions: Record<string, 'deprecate' | 'retain'>,
  ) => {
    if (!effectiveDraftId) return;
    setActionBusy('deprecations');
    setActionError(null);
    try {
      const updatedDetail = await apiClient.updateDraftDeprecations(
        activeDomainId,
        effectiveDraftId,
        decisions,
      );
      setDetail(updatedDetail);
      await refreshActiveCollections(activeDomainId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新整包废弃核准失败');
    } finally {
      setActionBusy(null);
    }
  };

  const handleUpdateModuleReview = async (
    moduleId: AtlasModuleId,
    status: 'approved' | 'changes_requested' | 'pending',
  ) => {
    if (!effectiveDraftId) return;
    setActionBusy(`mod-${moduleId}`);
    setActionError(null);
    try {
      const updatedDetail = await apiClient.updateDraftModuleReview(
        activeDomainId,
        effectiveDraftId,
        moduleId,
        { status, comment: reviewComment.trim() },
      );
      setDetail(updatedDetail);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新模块分区审定状态失败');
    } finally {
      setActionBusy(null);
    }
  };

  return {
    importModalOpen,
    setImportModalOpen,
    importKind,
    setImportKind,
    importTitle,
    setImportTitle,
    importDesc,
    setImportDesc,
    importLabel,
    setImportLabel,
    importMode,
    setImportMode,
    jsonText,
    setJsonText,
    archiveFile,
    setArchiveFile,
    importing,
    importError,
    setImportError,
    handleImportJson,
    handleImportArchive,
    handleRebase,
    handleReject,
    handleApproveRelease,
    handleDeprecationDecisions,
    handleUpdateModuleReview,
  };
}
