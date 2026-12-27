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
  EPISTEMIC_MODULE_ID_LIST,
  ONTIC_MODULE_ID_LIST,
  formatBuilderModuleBadge,
  getMaterialTotalMountedTerms,
  getMountedTermCount,
  isValidColdStartSlug,
  normalizeTargetModuleIds,
} from './builderTargetHelpers';

const ONTIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'ontic');
const EPISTEMIC_MODULES = ATLAS_V1_MODULES.filter((m) => m.domain === 'epistemic');
const ALL_MODULE_IDS: AtlasModuleId[] = ATLAS_V1_MODULES.map((m) => m.id);

export interface BuilderTargetPickerProps {
  domains: DomainInfo[];
  selectedDomainInfo: DomainInfo | null;
  draftMode: ExtractionMode;
  draftDomainId: string;
  draftBaselineVersion: string;
  draftColdDomainId: string;
  draftColdDomainName: string;
  draftTargetModuleIds: AtlasModuleId[];
  panoramaCoverage: PanoramaCoverageResponse | null;
  disabled?: boolean;
  creatingSession?: boolean;
  onChangeDraftMode: (mode: ExtractionMode) => void;
  onChangeDraftDomain: (domainId: string) => void;
  onChangeDraftBaselineVersion: (ver: string) => void;
  onChangeDraftColdDomainId: (id: string) => void;
  onChangeDraftColdDomainName: (name: string) => void;
  onChangeTargetModuleIds: (moduleIds: AtlasModuleId[]) => void;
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
  draftTargetModuleIds,
  panoramaCoverage,
  disabled = false,
  creatingSession = false,
  onChangeDraftMode,
  onChangeDraftDomain,
  onChangeDraftBaselineVersion,
  onChangeDraftColdDomainId,
  onChangeDraftColdDomainName,
  onChangeTargetModuleIds,
  onConfirmCreateSession,
}) => {
  const selectedIds = normalizeTargetModuleIds(draftTargetModuleIds);
  const selectedSet = new Set<AtlasModuleId>(selectedIds);
  const selectedMetas = selectedIds.map((id) => ATLAS_V1_MODULE_MAP[id]);
  const totalMaterialTerms =
    draftMode === 'incremental' && draftDomainId
      ? getMaterialTotalMountedTerms(panoramaCoverage, draftDomainId)
      : 0;

  // OW-37: Existing material ALWAYS runs unified incremental fusion, even when expanding unbuilt modules (e.g. M5).
  const isIncrementalFusion = draftMode === 'incremental' && selectedIds.length > 0;
  const isColdStartNew = draftMode === 'cold_start' && selectedIds.length > 0;

  const trimmedColdName = draftColdDomainName.trim();
  const trimmedColdId = draftColdDomainId.trim();
  const coldSlugInvalid =
    draftMode === 'cold_start' && !isValidColdStartSlug(trimmedColdId);

  const selectedLabelSummary = selectedIds
    .map((id) => {
      const name = ATLAS_V1_MODULE_MAP[id].name;
      if (draftMode === 'incremental' && draftDomainId) {
        const cnt = getMountedTermCount(panoramaCoverage, draftDomainId, id);
        if (cnt === 0) return `${name}（待扩充）`;
      }
      return name;
    })
    .join(' + ');

  const materialDisplayName =
    selectedDomainInfo?.display_name || draftDomainId || '当前材料';

  const actionKindLabel =
    selectedIds.length === 0
      ? '请至少勾选 1 个建模分区（支持 1～8 个模块灵活组合，直至全选 8 模块）'
      : isIncrementalFusion
        ? `在「${materialDisplayName}」统一大图（当前 ${totalMaterialTerms} 个术语）上增量融合 ${selectedLabelSummary}：保持既有 T-Box 骨架稳定，新增分区、下位概念与实例（A-Box）融合进同一张图`
        : `从零新建「${trimmedColdName || '新材料/领域'}」统一大图（已选 ${selectedIds.length}/8 模块：${formatBuilderModuleBadge(undefined, selectedIds)}，空白 V0.1 起步，不影响已有图谱）`;

  const actionToneClass = isIncrementalFusion
    ? 'is-incremental'
    : isColdStartNew
      ? 'is-cold-start'
      : 'is-neutral';

  const toggleModule = (modId: AtlasModuleId) => {
    if (selectedSet.has(modId)) {
      onChangeTargetModuleIds(selectedIds.filter((id) => id !== modId));
    } else {
      onChangeTargetModuleIds(normalizeTargetModuleIds([...selectedIds, modId]));
    }
  };

  const togglePreset = (presetIds: AtlasModuleId[]) => {
    const allIncluded = presetIds.every((id) => selectedSet.has(id));
    if (allIncluded) {
      onChangeTargetModuleIds(selectedIds.filter((id) => !presetIds.includes(id)));
    } else {
      onChangeTargetModuleIds(normalizeTargetModuleIds([...selectedIds, ...presetIds]));
    }
  };

  const allOnticSelected = ONTIC_MODULE_ID_LIST.every((id) => selectedSet.has(id));
  const allEpistemicSelected = EPISTEMIC_MODULE_ID_LIST.every((id) => selectedSet.has(id));
  const allEightSelected = selectedIds.length === ALL_MODULE_IDS.length;

  const renderModulePill = (m: (typeof ATLAS_V1_MODULES)[number]) => {
    const isSelected = selectedSet.has(m.id);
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
        onClick={() => toggleModule(m.id)}
      >
        <span className="atlas-mod-check" aria-hidden="true">
          {isSelected ? '✓' : '+'}
        </span>
        <span>{m.name}</span>
        {modCount !== null && (
          <span
            className={`atlas-mod-pill-count ${
              modCount > 0 ? 'is-mounted' : 'is-unbuilt'
            }`}
          >
            {modCount > 0 ? modCount : '待扩充'}
          </span>
        )}
      </button>
    );
  };

  return (
    <div
      className="builder-target-picker-v1"
      data-testid="builder-target-picker"
      data-selected-module={selectedIds[0] || 'none'}
      data-selected-modules={selectedIds.join(',') || 'none'}
      data-target-action={
        isIncrementalFusion ? 'incremental' : isColdStartNew ? 'cold_start' : 'none'
      }
      role="region"
      aria-label="选择建模材料与多模块分区"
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
              已有材料（增量融合）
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

      <div className="builder-module-presets-bar" aria-label="多模块快捷勾选">
        <span className="meta-text">
          勾选建模分区（已选 <strong>{selectedIds.length}</strong> / 8，支持多选与跨分区关联）：
        </span>
        <div className="builder-module-preset-actions">
          <button
            type="button"
            className={`builder-preset-chip ${allOnticSelected ? 'is-active' : ''}`}
            data-testid="builder-preset-cpspp"
            disabled={disabled}
            onClick={() => togglePreset(ONTIC_MODULE_ID_LIST)}
          >
            全选 C-PSPP
          </button>
          <button
            type="button"
            className={`builder-preset-chip is-epistemic ${allEpistemicSelected ? 'is-active' : ''}`}
            data-testid="builder-preset-epistemic"
            disabled={disabled}
            onClick={() => togglePreset(EPISTEMIC_MODULE_ID_LIST)}
          >
            全选认知域
          </button>
          <button
            type="button"
            className={`builder-preset-chip ${allEightSelected ? 'is-active' : ''}`}
            data-testid="builder-preset-all8"
            disabled={disabled}
            onClick={() =>
              onChangeTargetModuleIds(allEightSelected ? ['M2'] : [...ALL_MODULE_IDS])
            }
          >
            {allEightSelected ? '已选全 8 模块' : '全选 8 模块'}
          </button>
        </div>
      </div>

      <div className="atlas-mod-picker-rows" aria-label="所属模块多选">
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

      {selectedMetas.length > 0 && (
        <details
          className={`atlas-mod-boundary-box builder-boundary-details ${
            selectedMetas.every((m) => m.domain === 'epistemic') ? 'is-epistemic' : ''
          }`}
          data-testid="builder-module-boundary-preview"
        >
          <summary className="atlas-mod-boundary-title">
            <span>
              已选分区边界与融合说明 · {formatBuilderModuleBadge(undefined, selectedIds)}
            </span>
          </summary>
          {selectedMetas.map((meta) => (
            <div key={meta.id} className="builder-boundary-row">
              <strong>
                {meta.id} {meta.name}：
              </strong>
              <span>{meta.boundarySummary}</span>
            </div>
          ))}
          {selectedMetas.length > 1 && (
            <span className="meta-text">
              多分区协同：允许在以上 {selectedMetas.length} 个分区内同步建模，并建立跨分区语义连线（如 M1→M2→M3→M4→M5 及 M6–M8 观测连线）。
            </span>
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
            disabled={disabled || creatingSession || selectedIds.length === 0 || coldSlugInvalid}
            onClick={onConfirmCreateSession}
          >
            {creatingSession ? '正在保存目标…' : '确认锁定目标并创建会话'}
          </button>
        )}
      </div>
    </div>
  );
};
