import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE, apiClient } from '../../api/client';
import type { QaAttachmentItem } from '../../types/agentSession';

function makeDraftAttachmentSessionId(): string {
  return `qadraft_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

/**
 * Manages per-session QA attachments (both pre-session draft uploads and persisted session uploads),
 * with automatic cleanup of unpromoted `qadraft_*` directories on session switch, unmount, or `pagehide` (P1-5).
 */
export function useQaAttachments(activeSessionId: string | null) {
  const [draftAttachmentSid, setDraftAttachmentSid] = useState<string>(() =>
    makeDraftAttachmentSessionId(),
  );
  const [attachments, setAttachments] = useState<QaAttachmentItem[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const promotedOrCleanedRef = useRef<Set<string>>(new Set());
  const draftStateRef = useRef<{
    draftSid: string;
    hasDraftFiles: boolean;
    activeSessionId: string | null;
  }>({
    draftSid: draftAttachmentSid,
    hasDraftFiles: false,
    activeSessionId,
  });

  const targetSessionId = activeSessionId || draftAttachmentSid;

  const cleanupUnpromotedDraft = useCallback((draftSid: string, useKeepalive = false) => {
    if (!draftSid || !draftSid.startsWith('qadraft_')) return;
    if (promotedOrCleanedRef.current.has(draftSid)) return;
    promotedOrCleanedRef.current.add(draftSid);
    if (useKeepalive && typeof fetch === 'function') {
      void fetch(`${API_BASE}/agent/attachments/${encodeURIComponent(draftSid)}`, {
        method: 'DELETE',
        credentials: 'include',
        keepalive: true,
      }).catch(() => undefined);
      return;
    }
    void apiClient.deleteQaAttachments(draftSid).catch(() => undefined);
  }, []);

  const markDraftPromoted = useCallback((draftSid: string | null) => {
    if (draftSid && draftSid.startsWith('qadraft_')) {
      promotedOrCleanedRef.current.add(draftSid);
    }
  }, []);

  useEffect(() => {
    draftStateRef.current = {
      draftSid: draftAttachmentSid,
      hasDraftFiles: !activeSessionId && attachments.length > 0,
      activeSessionId,
    };
  }, [draftAttachmentSid, activeSessionId, attachments.length]);

  const refreshAttachments = useCallback(async (sid: string) => {
    try {
      const res = await apiClient.listQaAttachments(sid);
      setAttachments(res.attachments ?? []);
    } catch {
      setAttachments([]);
    }
  }, []);

  const prevActiveSidRef = useRef<string | null>(activeSessionId);
  useEffect(() => {
    const prevSid = prevActiveSidRef.current;
    prevActiveSidRef.current = activeSessionId;
    if (!prevSid && activeSessionId) {
      // Switched from draft mode to a persisted session; clean up any unpromoted draft uploads
      const cur = draftStateRef.current;
      if (cur.hasDraftFiles && !promotedOrCleanedRef.current.has(cur.draftSid)) {
        cleanupUnpromotedDraft(cur.draftSid, false);
        setDraftAttachmentSid(makeDraftAttachmentSessionId());
      }
    }
    if (activeSessionId) {
      void refreshAttachments(activeSessionId);
    } else {
      setAttachments([]);
    }
  }, [activeSessionId, cleanupUnpromotedDraft, refreshAttachments]);

  useEffect(() => {
    const handlePageHide = () => {
      const cur = draftStateRef.current;
      if (!cur.activeSessionId && cur.hasDraftFiles) {
        cleanupUnpromotedDraft(cur.draftSid, true);
      }
    };
    window.addEventListener('pagehide', handlePageHide);
    return () => {
      window.removeEventListener('pagehide', handlePageHide);
      const cur = draftStateRef.current;
      if (!cur.activeSessionId && cur.hasDraftFiles) {
        cleanupUnpromotedDraft(cur.draftSid, true);
      }
    };
  }, [cleanupUnpromotedDraft]);

  const handleUploadFiles = useCallback(
    async (files: FileList | File[]) => {
      const arr = Array.from(files);
      if (arr.length === 0 || uploading) return;
      setUploading(true);
      setUploadError(null);
      try {
        let latestList = attachments;
        for (const file of arr) {
          const fd = new FormData();
          fd.append('file', file);
          fd.append('qa_session_id', targetSessionId);
          const res = await apiClient.uploadQaAttachment(fd);
          latestList = res.attachments ?? latestList;
        }
        setAttachments(latestList);
      } catch (err) {
        setUploadError(err instanceof Error ? err.message : '上传文件解析失败');
      } finally {
        setUploading(false);
        if (fileInputRef.current) {
          fileInputRef.current.value = '';
        }
      }
    },
    [attachments, targetSessionId, uploading],
  );

  const handleRemoveAttachment = useCallback(
    async (attachmentId: string) => {
      try {
        const res = await apiClient.deleteSingleQaAttachment(targetSessionId, attachmentId);
        setAttachments(res.attachments ?? []);
      } catch {
        setAttachments((prev) => prev.filter((a) => a.attachment_id !== attachmentId));
      }
    },
    [targetSessionId],
  );

  const resetDraftAttachments = useCallback(
    (cleanupServer = false) => {
      if (cleanupServer && !activeSessionId && attachments.length > 0) {
        cleanupUnpromotedDraft(draftAttachmentSid, false);
      }
      setAttachments([]);
      setUploadError(null);
      setDraftAttachmentSid(makeDraftAttachmentSessionId());
    },
    [activeSessionId, attachments.length, cleanupUnpromotedDraft, draftAttachmentSid],
  );

  return {
    attachments,
    uploading,
    uploadError,
    setUploadError,
    fileInputRef,
    draftAttachmentSid: !activeSessionId && attachments.length > 0 ? draftAttachmentSid : null,
    markDraftPromoted,
    handleUploadFiles,
    handleRemoveAttachment,
    resetDraftAttachments,
    refreshAttachments,
  };
}
