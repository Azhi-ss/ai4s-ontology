import React from 'react';
import {
  ATLAS_V1_MODULES,
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type DomainInfo,
  type ExtractionMode,
  type PanoramaCoverageResponse,
} from '../../types/ontology';
import { AtlasSelect } from '../common/AtlasSelect';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';
import {
  getMountedTermCount,
  isValidAtlasModule,
  isValidColdStartSlug,
} from './builderTargetHelpers';

const ONTIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'ontic');
const EPISTEMIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'epistemic');

export interface BuilderTargetPickerProps {
  domains: DomainInfo[];
  selectedDomainInfo: DomainInfo | null;
  draftMode: ExtractionMode;
  draftDomainId: string;
  draftBaselineVersion: string;
  draftColdDomainId: string;
  draftColdDomainName: string;
  draftTargetModuleId: AtlasModuleId | '';
  panoramaCoverage: PanoramaCoverageResponse | null;
  disabled?: boolean;
  creatingSession?: boolean;
  onChangeDraftMode: (mode: ExtractionMode) => void;
  onChangeDraftDomain: (domainId: string) => void;
  onChangeDraftBaselineVersion: (ver: string) => void;
  onChangeDraftColdDomainId: (id: string) => void;
  onChangeDraftColdDomainName: (name: string) => void;
  onChangeTargetModuleId: (moduleId: AtlasModuleId | '') => void;
  onConfirmCreateSession?: () => void;
}

export const BuilderTargetPicker: React.FC<BuilderTargetPickerProps> = ({
  domains,
  selectedDomainInfo,
  draftMode,
  draftDomainId,
  draftBaselineVersion,
  draftColdDomainId,
  draftColdDomainName,
  draftTargetModuleId,
  panoramaCoverage,
  disabled = false,
  creatingSession = false,
  onChangeDraftMode,
  onChangeDraftDomain,
  onChangeDraftBaselineVersion,
  onChangeDraftColdDomainId,
  onChangeDraftColdDomainName,
  onChangeTargetModuleId,
  onConfirmCreateSession,
}) => {
  const selectedMeta =
    draftTargetModuleId && isValidAtlasModule(draftTargetModuleId)
      ? ATLAS_V1_MODULE_MAP[draftTargetModuleId]
      : null;

  const mountedCountForSelection =
    draftMode === 'incremental' && draftDomainId && draftTargetModuleId
      ? getMountedTermCount(panoramaCoverage, draftDomainId, draftTargetModuleId)
      : null;

  const isIncrementalModule =
    draftMode === 'incremental' &&
    Boolean(draftTargetModuleId) &&
    typeof mountedCountForSelection === 'number' &&
    mountedCountForSelection > 0;

  const isColdStartModule =
    Boolean(draftTargetModuleId) &&
    (draftMode === 'cold_start' || mountedCountForSelection === 0);

  const trimmedColdName = draftColdDomainName.trim();
  const trimmedColdId = draftColdDomainId.trim();
  const coldSlugInvalid =
    draftMode === 'cold_start' && !isValidColdStartSlug(trimmedColdId);

  const actionKindLabel = !draftTargetModuleId
    ? '请先在下方锁定 1 个所属模块（M1–M8）'
    : isIncrementalModule
      ? `增量扩充既有单模块图谱（当前 ${mountedCountForSelection} 个术语）`
      : isColdStartModule
        ? draftMode === 'cold_start'
          ? `从零新建「${trimmedColdName || '新材料/领域'}」· ${selectedMeta?.name ?? draftTargetModuleId}（空白 V0.1 起步，不影响已有图谱）`
          : '冷启动新建单模块图谱（从 V0.1 启动）'
        : '请先在下方锁定所属模块';

  const actionToneClass = isIncrementalModule
    ? 'is-incremental'
    : isColdStartModule
      ? 'is-cold-start'
      : 'is-neutral';

  const renderModulePill = (m: (typeof ATLAS_V1_MODULES)[number]) => {
    const isSelected = draftTargetModuleId === m.id;
    const isEpistemic = m.domain === 'epistemic';
    const modCount =
      draftMode === 'incremental' && draftDomainId
        ? getMountedTermCount(panoramaCoverage, draftDomainId, m.id)
        : null;
    return (
      <button
        key={m.id}
        type="button"
        data-testid={`builder-module-pill-${m.id}`}
        className={`atlas-mod-pill ${isEpistemic ? 'is-epistemic' : ''} ${
          isSelected ? 'is-selected' : ''
        }`}
        aria-pressed={isSelected}
        disabled={disabled}
        title={m.shortDesc}
        onClick={() => onChangeTargetModuleId(isSelected ? '' : m.id)}
      >
        <span>{m.name}</span>
        {modCount !== null && (
          <span
            className={`atlas-mod-pill-count ${
              modCount > 0 ? 'is-mounted' : 'is-unbuilt'
            }`}
          >
            {modCount > 0 ? modCount : '未建'}
          </span>
        )}
      </button>
    );
  };

  return (
    <div
      className="builder-target-picker-v1"
      data-testid="builder-target-picker"
      data-selected-module={draftTargetModuleId || 'none'}
      data-target-action={
        isIncrementalModule ? 'incremental' : isColdStartModule ? 'cold_start' : 'all'
      }
      role="region"
      aria-label="选择建模目标与所属模块"
    >
      <div className="builder-target-top-row">
        <div className="builder-target-material-controls">
          <span className="field-label">材料/领域：</span>
          <div
            className="builder-mode-segmented"
            role="tablist"
            aria-label="建模起点模式"
          >
            <button
              type="button"
              role="tab"
              data-testid="builder-mode-incremental"
              className={`builder-target-pill ${
                draftMode === 'incremental' ? 'is-selected' : ''
              }`}
              aria-selected={draftMode === 'incremental'}
              aria-pressed={draftMode === 'incremental'}
              disabled={disabled || domains.length === 0}
              onClick={() => onChangeDraftMode('incremental')}
            >
              已有材料
            </button>
            <button
              type="button"
              role="tab"
              data-testid="builder-mode-cold-start"
              className={`builder-target-pill ${
                draftMode === 'cold_start' ? 'is-selected' : ''
              }`}
              aria-selected={draftMode === 'cold_start'}
              aria-pressed={draftMode === 'cold_start'}
              disabled={disabled}
              onClick={() => onChangeDraftMode('cold_start')}
            >
              + 新建材料/领域
            </button>
          </div>

          {draftMode === 'incremental' ? (
            <>
              <AtlasSelect
                id="builder-domain-select"
                ariaLabel="增量目标领域"
                testId="builder-target-domain-select"
                className="header-select"
                value={draftDomainId}
                disabled={disabled}
                options={domains.map((d) => ({
                  value: d.id,
                  label: d.display_name,
                }))}
                onChange={onChangeDraftDomain}
              />
              <AtlasSelect
                ariaLabel="锁定基线版本"
                testId="builder-target-version-select"
                className="header-select"
                value={draftBaselineVersion}
                disabled={disabled}
                options={(selectedDomainInfo?.release_versions?.length
                  ? selectedDomainInfo.release_versions
                  : [draftBaselineVersion]
                ).map((ver) => ({
                  value: ver,
                  label: `基线 ${formatDisplayVersion(ver)}`,
                  title: formatVersionTitle(ver),
                }))}
                onChange={onChangeDraftBaselineVersion}
              />
            </>
          ) : (
            <div className="builder-cold-inputs-row">
              <input
                id="builder-new-domain-name"
                type="text"
                aria-label="目标新领域名称"
                data-testid="builder-cold-domain-name-input"
                className="builder-cold-input"
                value={draftColdDomainName}
                disabled={disabled}
                onChange={(e) => onChangeDraftColdDomainName(e.target.value)}
                placeholder="输入新材料/领域名（如：钙钛矿、固态电池）"
              />
              <input
                id="builder-new-domain-id"
                type="text"
                aria-label="新材料领域 ID（可选）"
                data-testid="builder-new-domain-id"
                className={`builder-cold-id-input ${coldSlugInvalid ? 'is-invalid' : ''}`}
                value={draftColdDomainId}
                disabled={disabled}
                onChange={(e) => onChangeDraftColdDomainId(e.target.value)}
                placeholder="英文标识（可选，留空自动生成）"
              />
            </div>
          )}
        </div>
        <span className="meta-text">发送首句后锁定</span>
      </div>

      {coldSlugInvalid && (
        <div className="builder-slug-error" role="alert" data-testid="builder-cold-slug-error">
          英文标识仅允许小写字母、数字、下划线或连字符（[a-z0-9_-]），且须以字母或数字开头；留空将自动安全生成。
        </div>
      )}

      <div className="atlas-mod-picker-rows" aria-label="所属模块单选">
        <div className="atlas-mod-row">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <span className="atlas-mod-row-label">
              客观本体域 OnticDomain (C-PSPP)
            </span>
          </div>
          <div className="atlas-mod-pills">{ONTIC_MODULES.map(renderModulePill)}</div>
        </div>

        <div className="atlas-mod-row">
          <span className="atlas-mod-row-label is-epistemic">
            认知观测域 EpistemicDomain
          </span>
          <div className="atlas-mod-pills">{EPISTEMIC_MODULES.map(renderModulePill)}</div>
        </div>
      </div>

      {selectedMeta && (
        <details
          className={`atlas-mod-boundary-box builder-boundary-details ${
            selectedMeta.domain === 'epistemic' ? 'is-epistemic' : ''
          }`}
          data-testid="builder-module-boundary-preview"
        >
          <summary className="atlas-mod-boundary-title">
            <span>
              模块边界 · {selectedMeta.name}
            </span>
          </summary>
          <span>范围边界：{selectedMeta.boundarySummary}</span>
          <span className="atlas-mod-boundary-neg">禁入内容：{selectedMeta.negativeBoundary}</span>
          {selectedMeta.standardAnchors.length > 0 && (
            <div className="atlas-mod-anchors">
              {selectedMeta.standardAnchors.map((anc) => (
                <span key={anc} className="atlas-mod-anchor-tag">
                  {anc}
                </span>
              ))}
            </div>
          )}
        </details>
      )}

      <div className="builder-target-status-strip">
        <span
          className={`builder-mode-status-badge ${actionToneClass}`}
          data-testid="builder-module-mode-indicator"
        >
          {actionKindLabel}
        </span>

        {onConfirmCreateSession && (
          <button
            type="button"
            className="builder-target-confirm-btn"
            data-testid="builder-create-session-confirm"
            disabled={disabled || creatingSession || !draftTargetModuleId || coldSlugInvalid}
            onClick={onConfirmCreateSession}
          >
            {creatingSession ? '正在保存目标…' : '确认锁定目标并创建会话'}
          </button>
        )}
      </div>
    </div>
  );
};
