/** Dedicated types for agent attachments, inline model selection, and composer chips. */

export interface QaAttachmentItem {
  attachment_id: string;
  source_id: string;
  filename: string;
  format: string;
  byte_size: number;
  char_count: number;
  block_count: number;
  readable: boolean;
  warning?: string | null;
  preview_snippet?: string;
  raw_rel_path?: string;
  parsed_rel_path?: string;
  uploaded_at: string;
}

export interface QaAttachmentUploadResponse {
  ok: boolean;
  qa_session_id: string;
  attachment: QaAttachmentItem;
  attachments: QaAttachmentItem[];
}

export interface ComposerAttachmentChip {
  id: string;
  label: string;
  format: string;
  metaText?: string;
  pending?: boolean;
  unreadable?: boolean;
  onInspect?: () => void;
  onRemove?: () => void;
}

export const SUPPORTED_UPLOAD_ACCEPT =
  '.pdf,.xml,.nxml,.md,.txt,.csv,.tsv,.json,.html,.htm,.docx,application/pdf,application/xml,text/xml,text/plain,text/markdown,text/csv,application/json,text/html,application/vnd.openxmlformats-officedocument.wordprocessingml.document';

export const SUPPORTED_UPLOAD_FORMATS_LABEL = 'PDF / XML / MD / TXT / CSV / JSON / DOCX';

export function formatFileSizeShort(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function inferFormatBadgeFromFilename(filename: string): string {
  const parts = filename.trim().split('.');
  if (parts.length < 2) return 'FILE';
  const ext = parts[parts.length - 1].toUpperCase();
  if (ext === 'NXML') return 'XML';
  if (ext === 'HTM') return 'HTML';
  return ext.slice(0, 5) || 'FILE';
}
