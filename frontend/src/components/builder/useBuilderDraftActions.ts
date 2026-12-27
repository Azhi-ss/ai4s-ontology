import React, { useMemo, useState } from 'react';
import { apiClient } from '../../api/client';
import type {
  ExtractionSessionDetail,
  ExtractionSessionSummary,
} from '../../types/ontology';
import {
  type DependencyConflictState,
  parseDependencyConflictError,
} from '../termHelpers';

interface UseBuilderDraftActionsArgs {
  activeSession: ExtractionSessionDetail | null;
  runningTurn: boolean;
  fileInputRef: React.RefObject<HTMLInputElement>;
  ensureSessionOnServer: () => Promise<ExtractionSessionDetail>;
  setActiveSession: React.Dispatch<React.SetStateAction<ExtractionSessionDetail | null>>;
  setSessions: React.Dispatch<React.SetStateAction<ExtractionSessionSummary[]>>;
  setShowCanvas: React.Dispatch<React.SetStateAction<boolean>>;
  setCanvasTab: React.Dispatch<React.SetStateAction<'graph' | 'terms' | 'materials'>>;
  setErrorBanner: React.Dispatch<React.SetStateAction<string | null>>;
}

export function useBuilderDraftActions({
  activeSession,
  runningTurn,
  fileInputRef,
  ensureSessionOnServer,
  setActiveSession,
  setSessions,
  setCanvasTab,
  setErrorBanner,
}: UseBuilderDraftActionsArgs) {
  const [uploadingFile, setUploadingFile] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [submittingDraft, setSubmittingDraft] = useState(false);
  const [submitConflict, setSubmitConflict] = useState<DependencyConflictState | null>(null);

  const excludedSet = useMemo(
    () => new Set(activeSession?.excluded_codes ?? []),
    [activeSession?.excluded_codes],
  );

  const handleRemovePendingFile = (index: number) => {
    setPendingFiles((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleClearPendingFiles = () => {
    setPendingFiles([]);
  };

  const handleUploadFiles = async (files: FileList | File[]) => {
    const fileArr = Array.from(files);
    if (fileArr.length === 0 || uploadingFile || runningTurn) return;
    setErrorBanner(null);
    setUploadNotice(null);

    // Pre-lock staging: before a session is created on server, stage attachments cleanly in the pill composer
    if (!activeSession) {
      setPendingFiles((prev) => {
        const existingKeys = new Set(prev.map((f) => `${f.name}:${f.size}`));
        const added = fileArr.filter((f) => !existingKeys.has(`${f.name}:${f.size}`));
        return [...prev, ...added];
      });
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    setUploadingFile(true);
    try {
      let sess = await ensureSessionOnServer();
      const uploadedTitles: string[] = [];
      for (const file of fileArr) {
        const fd = new FormData();
        fd.append('file', file);
        const upRes = await apiClient.uploadExtractionSessionLiterature(sess.session_id, fd);
        sess = upRes.session;
        uploadedTitles.push(`${upRes.entry.title.slice(0, 42)}（${upRes.block_count} 段）`);
      }
      setActiveSession(sess);
      setUploadNotice(`已解析并挂载到本会话文件区：${uploadedTitles.join('；')}`);
      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '上传文件解析失败');
    } finally {
      setUploadingFile(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleToggleCandidatePaper = async (candidateId: string, checked: boolean) => {
    if (!activeSession || runningTurn) return;
    const nextCandidates = activeSession.candidate_papers.map((c) =>
      c.candidate_id === candidateId ? { ...c, selected: checked } : c,
    );
    setActiveSession({ ...activeSession, candidate_papers: nextCandidates });
    const nextSelectedIds = nextCandidates.filter((c) => c.selected).map((c) => c.candidate_id);
    try {
      const patched = await apiClient.patchExtractionSession(activeSession.session_id, {
        selected_candidate_ids: nextSelectedIds,
      });
      setActiveSession(patched.session);
    } catch {
      // Best-effort sync; confirmed list is also sent with start_extraction
    }
  };

  const handleToggleExcludedCode = async (code: string, includeTerm: boolean) => {
    if (!activeSession) return;
    const next = new Set(excludedSet);
    if (includeTerm) {
      next.delete(code);
    } else {
      next.add(code);
    }
    const nextArr = Array.from(next);
    setSubmitConflict(null);
    setActiveSession({ ...activeSession, excluded_codes: nextArr });
    try {
      const patched = await apiClient.patchExtractionSession(activeSession.session_id, {
        excluded_codes: nextArr,
      });
      setActiveSession(patched.session);
    } catch {
      // Keep local selection state
    }
  };

  const handleResetExcludedCodes = () => {
    if (!activeSession) return;
    setSubmitConflict(null);
    setActiveSession({ ...activeSession, excluded_codes: [] });
    void apiClient.patchExtractionSession(activeSession.session_id, { excluded_codes: [] });
  };

  const handleSubmitForAudit = async () => {
    if (!activeSession || submittingDraft || runningTurn) return;
    setSubmittingDraft(true);
    setErrorBanner(null);
    setSubmitConflict(null);
    try {
      const res = await apiClient.submitExtractionSessionDraft(activeSession.session_id, {
        excluded_codes: Array.from(excludedSet),
      });
      setActiveSession(res.session);
      const listRes = await apiClient.listExtractionSessions();
      setSessions(listRes.sessions ?? []);
    } catch (err) {
      const conflict = parseDependencyConflictError(err, Array.from(excludedSet));
      if (conflict) {
        setSubmitConflict(conflict);
        setCanvasTab('terms');
      } else {
        setErrorBanner(err instanceof Error ? err.message : '提交待审草稿失败');
      }
    } finally {
      setSubmittingDraft(false);
    }
  };

  return {
    uploadingFile,
    uploadNotice,
    setUploadNotice,
    pendingFiles,
    handleRemovePendingFile,
    handleClearPendingFiles,
    submittingDraft,
    submitConflict,
    setSubmitConflict,
    excludedSet,
    handleUploadFiles,
    handleToggleCandidatePaper,
    handleToggleExcludedCode,
    handleResetExcludedCodes,
    handleSubmitForAudit,
  };
}
