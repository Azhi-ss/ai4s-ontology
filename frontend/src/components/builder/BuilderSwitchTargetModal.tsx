import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ChromeIconButton, CloseModalIcon } from '../common/ChromeIconButtons';
import type {
  AtlasModuleId,
  DomainInfo,
  ExtractionMode,
  ExtractionSessionDetail,
  PanoramaCoverageResponse,
} from '../../types/ontology';
import { BuilderTargetPicker } from './BuilderTargetPicker';
import { isValidColdStartSlug, normalizeTargetModuleIds } from './builderTargetHelpers';

export interface SwitchTargetSelection {
  mode: ExtractionMode;
  domainId: string;
  baselineVersion: string;
  coldDomainId: string;
  coldDomainName: string;
  targetModuleIds: AtlasModuleId[];
}

interface BuilderSwitchTargetModalProps {
  open: boolean;
  domains: DomainInfo[];
  currentSession: ExtractionSessionDetail | null;
  panoramaCoverage: PanoramaCoverageResponse | null;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: (selection: SwitchTargetSelection) => void;
}

export const BuilderSwitchTargetModal: React.FC<BuilderSwitchTargetModalProps> = ({
  open,
  domains,
  currentSession,
  panoramaCoverage,
  busy = false,
  onCancel,
  onConfirm,
}) => {
  const [mode, setMode] = useState<ExtractionMode>('incremental');
  const [domainId, setDomainId] = useState<string>(domains[0]?.id ?? '');
  const [baselineVersion, setBaselineVersion] = useState<string>(
    domains[0]?.head_version ?? '',
  );
  const [coldDomainId, setColdDomainId] = useState<string>('');
  const [coldDomainName, setColdDomainName] = useState<string>('');
  const [targetModuleIds, setTargetModuleIds] = useState<AtlasModuleId[]>(['M2']);
  const wasOpenRef = useRef(false);

  // Initialize form state ONLY on false -> true transition so background refreshes never wipe user input
  useEffect(() => {
    const justOpened = open && !wasOpenRef.current;
    wasOpenRef.current = open;
    if (!justOpened) return;
    if (currentSession) {
      setMode(currentSession.mode);
      const restored = normalizeTargetModuleIds(
        currentSession.target_module_ids,
        currentSession.target_module_id,
      );
      setTargetModuleIds(restored.length > 0 ? restored : ['M2']);
      if (currentSession.mode === 'incremental') {
        setDomainId(currentSession.domain_id || domains[0]?.id || '');
        setBaselineVersion(currentSession.baseline_version || domains[0]?.head_version || '');
        setColdDomainId('');
        setColdDomainName('');
      } else {
        setDomainId(domains[0]?.id || '');
        setBaselineVersion(domains[0]?.head_version || '');
        setColdDomainId('');
        setColdDomainName(currentSession.domain_name || '');
      }
    }
  }, [open, currentSession, domains]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onCancel();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, busy, onCancel]);

  const selectedDomainInfo = useMemo(
    () => domains.find((d) => d.id === domainId) ?? domains[0] ?? null,
    [domains, domainId],
  );

  if (!open) return null;

  const coldSlugInvalid =
    mode === 'cold_start' && !isValidColdStartSlug(coldDomainId);

  const canConfirm = targetModuleIds.length > 0 && !coldSlugInvalid && !busy;

  return (
    <div
      className="builder-switch-modal-backdrop"
      data-testid="builder-switch-target-modal"
      role="dialog"
      aria-modal="true"
      aria-label="切换建模目标"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div className="builder-switch-modal-card">
        <div className="builder-switch-modal-head">
          <div className="stack-xs">
            <h3>切换建模目标（开启新目标会话）</h3>
            <p className="meta-text">
              当前会话已锁定原建模目标并保留在左侧历史列表中；确认新目标后将基于新材料/模块开启独立会话，点击取消可留在当前对话。
            </p>
          </div>
          <ChromeIconButton
            size="sm"
            label="关闭切换目标弹窗"
            disabled={busy}
            icon={<CloseModalIcon size={16} />}
            onClick={onCancel}
          />
        </div>

        <BuilderTargetPicker
          domains={domains}
          selectedDomainInfo={selectedDomainInfo}
          draftMode={mode}
          draftDomainId={domainId}
          draftBaselineVersion={baselineVersion}
          draftColdDomainId={coldDomainId}
          draftColdDomainName={coldDomainName}
          draftTargetModuleIds={targetModuleIds}
          panoramaCoverage={panoramaCoverage}
          disabled={busy}
          onChangeDraftMode={setMode}
          onChangeDraftDomain={(nextDid) => {
            setDomainId(nextDid);
            const dom = domains.find((d) => d.id === nextDid);
            if (dom) setBaselineVersion(dom.head_version);
          }}
          onChangeDraftBaselineVersion={setBaselineVersion}
          onChangeDraftColdDomainId={setColdDomainId}
          onChangeDraftColdDomainName={setColdDomainName}
          onChangeTargetModuleIds={setTargetModuleIds}
        />

        <div className="builder-switch-modal-foot">
          <button
            type="button"
            className="btn-ghost"
            data-testid="btn-builder-switch-cancel"
            disabled={busy}
            onClick={onCancel}
          >
            取消，留在当前会话
          </button>
          <button
            type="button"
            className="btn-primary"
            data-testid="btn-builder-switch-confirm"
            disabled={!canConfirm}
            onClick={() => {
              if (targetModuleIds.length === 0) return;
              onConfirm({
                mode,
                domainId,
                baselineVersion,
                coldDomainId: coldDomainId.trim(),
                coldDomainName: coldDomainName.trim(),
                targetModuleIds,
              });
            }}
          >
            {busy ? '正在创建新目标会话…' : '确认并开启新目标会话'}
          </button>
        </div>
      </div>
    </div>
  );
};
