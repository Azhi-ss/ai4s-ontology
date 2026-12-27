import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import {
  SUPPORTED_UPLOAD_ACCEPT,
  SUPPORTED_UPLOAD_FORMATS_LABEL,
  type ComposerAttachmentChip,
} from '../../types/agentSession';
import type { AgentConfigStatus } from '../../types/ontology';
import { AtlasSelect, type AtlasSelectOption } from './AtlasSelect';
import { CloseModalIcon } from './ChromeIconButtons';
import '../../styles/agent-composer.css';

const PlusUploadIcon: React.FC<{ size?: number }> = ({ size = 18 }) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill="none"
    stroke="currentColor"
    strokeWidth={1.75}
    strokeLinecap="round"
    aria-hidden="true"
  >
    <path d="M9 3.75v10.5M3.75 9h10.5" />
  </svg>
);

const PaperclipFileIcon: React.FC<{ size?: number }> = ({ size = 15 }) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill="none"
    stroke="currentColor"
    strokeWidth={1.55}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M13.5 8.15 7.9 13.75a3.1 3.1 0 0 1-4.38-4.38l6.35-6.35a2.1 2.1 0 1 1 2.97 2.97L6.5 12.33a1.05 1.05 0 0 1-1.48-1.48l5.55-5.55" />
  </svg>
);

const SendArrowUpIcon: React.FC<{ size?: number }> = ({ size = 16 }) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill="none"
    stroke="currentColor"
    strokeWidth={1.9}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M9 14V4.5M4.75 8.5 9 4.25 13.25 8.5" />
  </svg>
);

const StopSquareIcon: React.FC<{ size?: number }> = ({ size = 13 }) => (
  <svg viewBox="0 0 16 16" width={size} height={size} fill="currentColor" aria-hidden="true">
    <rect x="3.5" y="3.5" width="9" height="9" rx="1.8" />
  </svg>
);

export function buildComposerModelSelectorState(
  agentConfig: AgentConfigStatus | null,
): { value: string; options: AtlasSelectOption[] } {
  const options: AtlasSelectOption[] = [];
  const candidates = agentConfig?.candidate_models ?? [];

  if (candidates.length > 0) {
    for (const c of candidates) {
      const shortName = c.model.length > 26 ? `${c.model.slice(0, 24)}…` : c.model;
      options.push({
        value: `cand:${c.id}`,
        label: shortName,
        title: c.label,
        description: c.provider_name,
      });
    }
  } else if (agentConfig?.online && agentConfig.model) {
    options.push({
      value: 'auto',
      label: agentConfig.model,
      description: '当前在线模型',
    });
  }

  options.push({
    value: 'auto',
    label: '自动默认',
    description: agentConfig?.online ? `当前：${agentConfig.model}` : '按本机配置自动选择',
  });
  options.push({
    value: 'offline',
    label: '离线沙箱',
    description: '确定性本地工具回退',
  });

  // Deduplicate by value preserving first occurrence
  const dedup: AtlasSelectOption[] = [];
  const seen = new Set<string>();
  for (const opt of options) {
    if (seen.has(opt.value)) continue;
    seen.add(opt.value);
    dedup.push(opt);
  }

  let currentValue = 'auto';
  if (agentConfig) {
    if (!agentConfig.online || agentConfig.mode === 'offline') {
      currentValue = 'offline';
    } else if (agentConfig.provider_id && agentConfig.model) {
      const candVal = `cand:${agentConfig.provider_id}:${agentConfig.model}`;
      if (dedup.some((o) => o.value === candVal)) {
        currentValue = candVal;
      }
    }
  }
  return { value: currentValue, options: dedup };
}

export interface AgentPillComposerProps {
  value: string;
  placeholder: string;
  ariaLabel: string;
  inputTestId: string;
  sendTestId: string;
  stopTestId?: string;
  uploadTriggerTestId: string;
  uploadInputTestId: string;
  modelSelectTestId?: string;
  busy?: boolean;
  stopping?: boolean;
  uploading?: boolean;
  sendDisabled?: boolean;
  dragActive?: boolean;
  className?: string;
  minRows?: number;
  attachments?: ComposerAttachmentChip[];
  topAccessory?: React.ReactNode;
  leftAccessory?: React.ReactNode;
  agentConfig?: AgentConfigStatus | null;
  selectedModelValue?: string;
  modelOptions?: AtlasSelectOption[];
  modelSelectDisabled?: boolean;
  onSelectModel?: (nextVal: string) => void;
  textareaRef?: React.RefObject<HTMLTextAreaElement>;
  fileInputRef?: React.RefObject<HTMLInputElement>;
  onChange: (nextVal: string) => void;
  onSubmit: () => void;
  onStop?: () => void;
  onUploadFiles: (files: FileList) => void;
  onSetDragActive?: (active: boolean) => void;
  onTextareaKeyDown?: (e: React.KeyboardEvent<HTMLTextAreaElement>) => boolean | void;
}

export const AgentPillComposer: React.FC<AgentPillComposerProps> = ({
  value,
  placeholder,
  ariaLabel,
  inputTestId,
  sendTestId,
  stopTestId,
  uploadTriggerTestId,
  uploadInputTestId,
  modelSelectTestId = 'composer-model-select',
  busy = false,
  stopping = false,
  uploading = false,
  sendDisabled = false,
  dragActive = false,
  className = '',
  minRows = 2,
  attachments = [],
  topAccessory,
  leftAccessory,
  agentConfig = null,
  selectedModelValue,
  modelOptions,
  modelSelectDisabled = false,
  onSelectModel,
  textareaRef: externalTextareaRef,
  fileInputRef: externalFileInputRef,
  onChange,
  onSubmit,
  onStop,
  onUploadFiles,
  onSetDragActive,
  onTextareaKeyDown,
}) => {
  const internalTextareaRef = useRef<HTMLTextAreaElement | null>(null);
  const internalFileInputRef = useRef<HTMLInputElement | null>(null);
  const resolvedTextareaRef = externalTextareaRef ?? internalTextareaRef;
  const resolvedFileInputRef = externalFileInputRef ?? internalFileInputRef;

  const plusBtnRef = useRef<HTMLButtonElement | null>(null);
  const uploadMenuRef = useRef<HTMLDivElement | null>(null);
  const [uploadMenuOpen, setUploadMenuOpen] = useState(false);
  const [uploadMenuPos, setUploadMenuPos] = useState<{ top: number; left: number } | null>(null);

  const derivedModelState = useMemo(
    () => buildComposerModelSelectorState(agentConfig),
    [agentConfig],
  );
  const effectiveModelValue = selectedModelValue ?? derivedModelState.value;
  const effectiveModelOptions = modelOptions ?? derivedModelState.options;

  // Auto-resize textarea up to 180px
  useLayoutEffect(() => {
    const el = resolvedTextareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const nextH = Math.min(Math.max(el.scrollHeight, minRows * 22 + 12), 180);
    el.style.height = `${nextH}px`;
  }, [value, minRows, resolvedTextareaRef]);

  const positionUploadMenu = useCallback(() => {
    const btn = plusBtnRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const menuH = uploadMenuRef.current?.offsetHeight ?? 68;
    const menuW = uploadMenuRef.current?.offsetWidth ?? 232;
    const vw = window.innerWidth;
    const top = Math.max(8, Math.round(rect.top - menuH - 8));
    const left = Math.max(8, Math.min(Math.round(rect.left), vw - menuW - 8));
    setUploadMenuPos({ top, left });
  }, []);

  useLayoutEffect(() => {
    if (!uploadMenuOpen) return;
    positionUploadMenu();
    const raf = window.requestAnimationFrame(positionUploadMenu);
    return () => window.cancelAnimationFrame(raf);
  }, [uploadMenuOpen, positionUploadMenu]);

  useEffect(() => {
    if (!uploadMenuOpen) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target;
      if (!(target instanceof Node)) return;
      if (plusBtnRef.current?.contains(target)) return;
      if (uploadMenuRef.current?.contains(target)) return;
      setUploadMenuOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setUploadMenuOpen(false);
        plusBtnRef.current?.focus();
      }
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', positionUploadMenu);
    window.addEventListener('scroll', positionUploadMenu, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('resize', positionUploadMenu);
      window.removeEventListener('scroll', positionUploadMenu, true);
    };
  }, [uploadMenuOpen, positionUploadMenu]);

  const handleOpenFileDialog = () => {
    setUploadMenuOpen(false);
    resolvedFileInputRef.current?.click();
  };

  const canSend = !busy && !sendDisabled && Boolean(value.trim());

  return (
    <form
      className={`agent-pill-composer-form ${dragActive ? 'is-drag-active' : ''} ${className}`.trim()}
      onDragOver={(e) => {
        e.preventDefault();
        onSetDragActive?.(true);
      }}
      onDragLeave={() => onSetDragActive?.(false)}
      onDrop={(e) => {
        e.preventDefault();
        onSetDragActive?.(false);
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          onUploadFiles(e.dataTransfer.files);
        }
      }}
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSubmit();
      }}
    >
      <input
        ref={resolvedFileInputRef}
        type="file"
        accept={SUPPORTED_UPLOAD_ACCEPT}
        multiple
        data-testid={uploadInputTestId}
        style={{ display: 'none' }}
        onChange={(e) => {
          if (e.target.files && e.target.files.length > 0) {
            onUploadFiles(e.target.files);
          }
        }}
      />

      {topAccessory && <div className="agent-pill-top-accessory">{topAccessory}</div>}

      <div className="agent-pill-shell" data-testid="agent-pill-composer">
        {attachments.length > 0 && (
          <div className="agent-pill-attachments" data-testid="composer-attachments-row">
            {attachments.map((att) => (
              <div
                key={att.id}
                className={`agent-pill-chip${att.pending ? ' is-pending' : ''}${
                  att.unreadable ? ' is-warning' : ''
                }`}
                data-testid={`composer-attachment-chip-${att.id}`}
              >
                <span className="agent-pill-chip-fmt">{att.format}</span>
                {att.onInspect ? (
                  <button
                    type="button"
                    className="agent-pill-chip-name-btn"
                    title={att.label}
                    onClick={att.onInspect}
                  >
                    {att.label}
                  </button>
                ) : (
                  <span className="agent-pill-chip-name" title={att.label}>
                    {att.label}
                  </span>
                )}
                {att.metaText && <span className="agent-pill-chip-meta">{att.metaText}</span>}
                {att.onRemove && (
                  <button
                    type="button"
                    className="agent-pill-chip-remove"
                    aria-label={`移除文件 ${att.label}`}
                    title={`移除 ${att.label}`}
                    data-testid={`btn-remove-attachment-${att.id}`}
                    onClick={att.onRemove}
                  >
                    <CloseModalIcon size={12} />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        <textarea
          ref={resolvedTextareaRef}
          className="agent-pill-textarea"
          data-testid={inputTestId}
          aria-label={ariaLabel}
          rows={minRows}
          value={value}
          disabled={busy}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (onTextareaKeyDown?.(e) === true) return;
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              if (canSend) onSubmit();
            }
          }}
        />

        <div className="agent-pill-toolbar">
          <div className="agent-pill-toolbar-left">
            <button
              ref={plusBtnRef}
              type="button"
              className={`agent-pill-plus-btn${uploadMenuOpen ? ' is-open' : ''}`}
              aria-label="上传文件"
              title={
                uploading
                  ? '正在解析上传文件…'
                  : `上传文件（支持 ${SUPPORTED_UPLOAD_FORMATS_LABEL}）`
              }
              aria-haspopup="menu"
              aria-expanded={uploadMenuOpen}
              data-testid={uploadTriggerTestId}
              disabled={uploading || busy}
              onClick={() => {
                if (uploadMenuOpen) {
                  setUploadMenuOpen(false);
                } else {
                  positionUploadMenu();
                  setUploadMenuOpen(true);
                }
              }}
            >
              <PlusUploadIcon size={18} />
            </button>
            {uploading && <span className="agent-pill-uploading-hint">解析上传中…</span>}
            {leftAccessory}
          </div>

          <div className="agent-pill-toolbar-right">
            {onSelectModel && effectiveModelOptions.length > 0 && (
              <AtlasSelect
                size="sm"
                preferPlacement="top"
                ariaLabel="选择推理模型"
                testId={modelSelectTestId}
                className="agent-pill-model-select"
                value={effectiveModelValue}
                options={effectiveModelOptions}
                disabled={busy || modelSelectDisabled}
                onChange={onSelectModel}
              />
            )}

            {busy && onStop ? (
              <button
                type="button"
                className="agent-pill-submit-btn is-stop"
                data-testid={stopTestId ?? sendTestId}
                aria-label={stopping ? '正在停止生成' : '停止生成'}
                title={stopping ? '正在停止生成…' : '停止生成'}
                disabled={stopping}
                onClick={onStop}
              >
                <StopSquareIcon size={13} />
              </button>
            ) : (
              <button
                type="submit"
                className="agent-pill-submit-btn"
                data-testid={sendTestId}
                aria-label="发送"
                title="发送（Enter）"
                disabled={!canSend}
              >
                <SendArrowUpIcon size={16} />
              </button>
            )}
          </div>
        </div>
      </div>

      {uploadMenuOpen &&
        uploadMenuPos &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={uploadMenuRef}
            role="menu"
            aria-label="上传文件菜单"
            className="agent-pill-upload-popover"
            data-testid="composer-upload-popover"
            style={{ top: `${uploadMenuPos.top}px`, left: `${uploadMenuPos.left}px` }}
          >
            <button
              type="button"
              role="menuitem"
              className="agent-pill-upload-option"
              data-testid="btn-upload-local-file"
              onClick={handleOpenFileDialog}
            >
              <PaperclipFileIcon size={15} />
              <span className="agent-pill-upload-option-text">
                <strong>上传文件</strong>
                <span>支持 {SUPPORTED_UPLOAD_FORMATS_LABEL}</span>
              </span>
            </button>
          </div>,
          document.body,
        )}
    </form>
  );
};
