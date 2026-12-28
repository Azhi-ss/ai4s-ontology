import React, { useEffect } from 'react';
import { ChromeIconButton, CloseModalIcon } from '../common/ChromeIconButtons';
import { stripModulePrefix } from '../termHelpers';
import type {
  DraftDetailResponse,
  ReleaseResponse,
  ReleasesResponse,
} from '../../types/ontology';
import type { DependencyConflictState } from '../termHelpers';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';

export type { DependencyConflictState };

export interface ReleaseDecisionStatusGroup {
  actionBusy: string | null;
  actionError: string | null;
  dependencyConflict: DependencyConflictState | null;
  releaseSuccess: ReleaseResponse | null;
  isReleasedOrRejected: boolean;
  isReleasePrimary: boolean;
  canRelease: boolean;
  hasComment: boolean;
  hasAllAddedExcluded: boolean;
  excludedCount: number;
  selectedAddedCount: number;
  totalAddedCount: number;
}

export interface ReleaseDecisionFormGroup {
  reviewComment: string;
  releaseVersion: string;
  releaseNotes: string;
  onChangeReviewComment: (val: string) => void;
  onChangeReleaseVersion: (val: string) => void;
  onChangeReleaseNotes: (val: string) => void;
}

export interface ReleaseDecisionActionsGroup {
  onCascadeExcludeDependents: (affectedCodes: string[]) => void;
  onResetAllExclusions: () => void;
  onReject: () => void;
  onApproveRelease: () => void;
}

interface ReleaseDecisionSectionProps {
  detail: DraftDetailResponse;
  activeDomainId: string;
  status: ReleaseDecisionStatusGroup;
  form: ReleaseDecisionFormGroup;
  actions: ReleaseDecisionActionsGroup;
}

export const ReleaseDecisionSection: React.FC<ReleaseDecisionSectionProps> = ({
  detail,
  activeDomainId,
  status,
  form,
  actions,
}) => {
  const {
    actionBusy,
    actionError,
    dependencyConflict,
    releaseSuccess,
    isReleasedOrRejected,
    isReleasePrimary,
    canRelease,
    hasComment,
    hasAllAddedExcluded,
    excludedCount,
    selectedAddedCount,
    totalAddedCount,
  } = status;
  const {
    reviewComment,
    releaseVersion,
    releaseNotes,
    onChangeReviewComment,
    onChangeReleaseVersion,
    onChangeReleaseNotes,
  } = form;
  const {
    onCascadeExcludeDependents,
    onResetAllExclusions,
    onReject,
    onApproveRelease,
  } = actions;
  return (
    <section className="flow-stage" aria-label="批准驳回与发版">
      <strong>审阅裁决与发版确认</strong>

      {dependencyConflict && (
        <div
          className="banner banner-error stack-sm"
          data-testid="excluded-dependency-conflict-banner"
          role="alert"
        >
          <div className="stack-sm" style={{ width: '100%' }}>
            <strong>词项剔除依赖冲突（422 阻断发版，防止悬空引用）</strong>
            <span className="wrap-anywhere">{dependencyConflict.message}</span>
            {dependencyConflict.dependencies.length > 0 && (
              <div className="stack-sm">
                {dependencyConflict.dependencies.map((dep, idx) => (
                  <div key={idx} className="meta-text code-id wrap-anywhere">
                    • 受影响词项 [{dep.code}] ({dep.field || dep.rule_id || 'ref'}) 依赖 [
                    {dep.depends_on || '已剔除项'}]
                  </div>
                ))}
              </div>
            )}
            {dependencyConflict.affectedCodes.length > 0 && (
              <div className="row-wrap">
                <button
                  type="button"
                  data-testid="btn-cascade-exclude-dependents"
                  onClick={() =>
                    onCascadeExcludeDependents(dependencyConflict.affectedCodes)
                  }
                >
                  联带取消勾选关联词项 ({dependencyConflict.affectedCodes.join(', ')})
                </button>
                <button type="button" onClick={onResetAllExclusions}>
                  恢复勾选全部词项
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {actionError && (
        <div className="banner banner-error">
          <span className="wrap-anywhere">{actionError}</span>
        </div>
      )}

      {hasAllAddedExcluded && !isReleasedOrRejected && (
        <div className="banner banner-warning">
          <span>
            已取消勾选全部新增词项；请至少保留 1 项新增词项，或点击左侧「驳回草稿」。
          </span>
        </div>
      )}

      {releaseSuccess && (
        <div className="banner banner-success">
          <span className="wrap-anywhere">
            发版成功：{releaseSuccess.version} · Git Tag{' '}
            {releaseSuccess.git_tag ?? `${activeDomainId}/${releaseSuccess.version}`}
          </span>
        </div>
      )}

      <div className="two-col-split">
        <div className="subtle-region form-grid">
          <div className="field-group">
            <label className="field-label" htmlFor="review-comment-input">
              审阅意见 *（批准与驳回均必填）
            </label>
            <input
              id="review-comment-input"
              data-testid="review-comment-input"
              type="text"
              required
              value={reviewComment}
              onChange={(e) => onChangeReviewComment(e.target.value)}
              placeholder="填写审阅结论、批准理由或驳回整改要求"
              disabled={isReleasedOrRejected}
            />
          </div>
          <div>
            <button
              type="button"
              className="btn-danger"
              data-testid="btn-reject-draft"
              disabled={actionBusy !== null || isReleasedOrRejected || !hasComment}
              onClick={onReject}
            >
              {actionBusy === 'reject' ? '正在驳回…' : '驳回草稿'}
            </button>
          </div>
        </div>

        <div className="subtle-region form-grid">
          <div className="field-group">
            <label className="field-label" htmlFor="release-version-input">
              确认新正式版本号 *
            </label>
            <input
              id="release-version-input"
              data-testid="release-version-input"
              type="text"
              value={releaseVersion}
              onChange={(e) => onChangeReleaseVersion(e.target.value)}
              placeholder="如 1.0.0+import.14"
              disabled={isReleasedOrRejected}
            />
            {detail.recommended_versions.length > 0 && (
              <div className="row-wrap">
                <span className="meta-text">推荐：</span>
                {detail.recommended_versions.map((ver) => (
                  <button
                    key={ver}
                    type="button"
                    disabled={isReleasedOrRejected}
                    onClick={() => onChangeReleaseVersion(ver)}
                  >
                    {ver}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="release-notes-input">
              发版附注（可选）
            </label>
            <input
              id="release-notes-input"
              type="text"
              value={releaseNotes}
              onChange={(e) => onChangeReleaseNotes(e.target.value)}
              placeholder="补充变更说明"
              disabled={isReleasedOrRejected}
            />
          </div>

          <div className="row-wrap">
            <button
              type="button"
              className={isReleasePrimary ? 'btn-primary' : ''}
              data-testid="btn-approve-release"
              disabled={actionBusy !== null || !canRelease}
              onClick={onApproveRelease}
            >
              {actionBusy === 'release'
                ? '正在发版…'
                : excludedCount > 0
                  ? `批准并发版（已选 ${selectedAddedCount}/${totalAddedCount}）`
                  : '批准并发版'}
            </button>
            {!isReleasedOrRejected && !hasComment && (
              <span className="meta-text">请先在左侧填写审阅意见</span>
            )}
          </div>
        </div>
      </div>
    </section>
  );
};

interface ReleaseHistoryTimelineProps {
  releasesData: ReleasesResponse | null;
}

export const ReleaseHistoryTimeline: React.FC<ReleaseHistoryTimelineProps> = ({
  releasesData,
}) => {
  return (
    <section
      className="flow-stage"
      data-testid="git-release-timeline"
      aria-label="版本时间线与 Git Tag"
    >
      <strong>版本时间线（Git Tag）</strong>
      {releasesData ? (
        <div className="stack-sm">
          {releasesData.git_tags && releasesData.git_tags.length > 0 && (
            <div className="row-wrap">
              <span className="meta-text">Tags：</span>
              {releasesData.git_tags.map((tagItem, idx) => {
                const label =
                  typeof tagItem === 'string'
                    ? tagItem
                    : String(tagItem.tag ?? tagItem.name ?? JSON.stringify(tagItem));
                return (
                  <span key={idx} className="tag tag-success">
                    {label}
                  </span>
                );
              })}
            </div>
          )}

          {releasesData.releases && releasesData.releases.length > 0 && (
            <div className="stack-sm">
              {releasesData.releases.map((rel, idx) => (
                <div
                  key={idx}
                  className="row-wrap"
                  style={{ justifyContent: 'space-between' }}
                >
                  <strong title={formatVersionTitle(String(rel.version ?? ''))}>
                    v{formatDisplayVersion(String(rel.version ?? ''))}
                  </strong>
                  <span className="meta-text">
                    {rel.released_by ? `${String(rel.released_by)}` : ''}
                    {rel.release_notes ? ` · ${stripModulePrefix(String(rel.release_notes))}` : ''}
                  </span>
                </div>
              ))}
            </div>
          )}

          {releasesData.review_events && releasesData.review_events.length > 0 && (
            <div className="stack-sm">
              <span className="field-label">审阅留痕</span>
              {releasesData.review_events.map((ev, idx) => (
                <div key={idx} className="meta-text wrap-anywhere">
                  [{String(ev.created_at ?? ev.timestamp ?? '')}]{' '}
                  {String(ev.action ?? ev.event_type ?? '')} ·{' '}
                  {ev.entity_type ? `${String(ev.entity_type)}:` : ''}
                  {ev.entity_id ? String(ev.entity_id) : String(ev.draft_id ?? '')}
                  {ev.actor_name ? ` · ${String(ev.actor_name)}` : ''}
                  {ev.comment ? ` · ${stripModulePrefix(String(ev.comment))}` : ''}
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <p className="meta-text">正在加载版本历史…</p>
      )}
    </section>
  );
};

interface DraftImportModalProps {
  open: boolean;
  activeHeadVersion: string;
  importKind: 'json' | 'archive';
  importMode: 'subgraph_upsert' | 'full_snapshot';
  importTitle: string;
  importDesc: string;
  importLabel: string;
  jsonText: string;
  importing: boolean;
  importError: string | null;
  onClose: () => void;
  onChangeImportKind: (kind: 'json' | 'archive') => void;
  onChangeImportMode: (mode: 'subgraph_upsert' | 'full_snapshot') => void;
  onChangeImportTitle: (val: string) => void;
  onChangeImportDesc: (val: string) => void;
  onChangeImportLabel: (val: string) => void;
  onChangeJsonText: (val: string) => void;
  onChangeArchiveFile: (file: File | null) => void;
  onSubmitJson: (e: React.FormEvent) => void;
  onSubmitArchive: (e: React.FormEvent) => void;
}

export const DraftImportModal: React.FC<DraftImportModalProps> = ({
  open,
  activeHeadVersion,
  importKind,
  importMode,
  importTitle,
  importDesc,
  importLabel,
  jsonText,
  importing,
  importError,
  onClose,
  onChangeImportKind,
  onChangeImportMode,
  onChangeImportTitle,
  onChangeImportDesc,
  onChangeImportLabel,
  onChangeJsonText,
  onChangeArchiveFile,
  onSubmitJson,
  onSubmitArchive,
}) => {
  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal-card"
        data-testid="draft-import-modal"
        role="dialog"
        aria-modal="true"
        aria-label="导入本体草稿"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <h3
            style={{ fontSize: '16px', fontWeight: 700 }}
            title={formatVersionTitle(activeHeadVersion)}
          >
            导入本体草稿（基线 {formatDisplayVersion(activeHeadVersion)}）
          </h3>
          <ChromeIconButton
            label="关闭"
            title="关闭导入本体草稿弹窗"
            icon={<CloseModalIcon size={16} />}
            onClick={onClose}
          />
        </div>

        <div className="row-wrap">
          <button
            type="button"
            className={importKind === 'json' ? 'is-selected' : ''}
            onClick={() => onChangeImportKind('json')}
          >
            粘贴 JSON 草稿
          </button>
          <button
            type="button"
            className={importKind === 'archive' ? 'is-selected' : ''}
            onClick={() => onChangeImportKind('archive')}
          >
            上传导出包 (ZIP / JSON)
          </button>
        </div>

        <div className="field-group">
          <span className="field-label">导入合并语义</span>
          <div className="row-wrap">
            <button
              type="button"
              data-testid="import-mode-subgraph_upsert"
              className={importMode === 'subgraph_upsert' ? 'is-selected' : ''}
              aria-pressed={importMode === 'subgraph_upsert'}
              onClick={() => onChangeImportMode('subgraph_upsert')}
            >
              局部增量 (subgraph_upsert)
            </button>
            <button
              type="button"
              data-testid="import-mode-full_snapshot"
              className={importMode === 'full_snapshot' ? 'is-selected' : ''}
              aria-pressed={importMode === 'full_snapshot'}
              onClick={() => onChangeImportMode('full_snapshot')}
            >
              整包快照对账 (full_snapshot)
            </button>
          </div>
        </div>

        {importKind === 'json' ? (
          <form className="form-grid" onSubmit={onSubmitJson}>
            <div className="row-wrap">
              <div className="field-group" style={{ flex: '2 1 200px' }}>
                <label className="field-label" htmlFor="modal-draft-title">
                  草稿标题（可选）
                </label>
                <input
                  id="modal-draft-title"
                  type="text"
                  value={importTitle}
                  onChange={(e) => onChangeImportTitle(e.target.value)}
                  placeholder="如：补充造粒工艺与粒度指标"
                />
              </div>
              <div className="field-group" style={{ flex: '1 1 100px' }}>
                <label className="field-label" htmlFor="modal-draft-label">
                  草稿标签
                </label>
                <input
                  id="modal-draft-label"
                  type="text"
                  value={importLabel}
                  onChange={(e) => onChangeImportLabel(e.target.value)}
                  placeholder="V0.2"
                />
              </div>
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="modal-draft-desc">
                变更说明（可选）
              </label>
              <input
                id="modal-draft-desc"
                type="text"
                value={importDesc}
                onChange={(e) => onChangeImportDesc(e.target.value)}
                placeholder="简述本次新增或修订范围"
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="draft-json-input">
                草稿 JSON 内容
              </label>
              <textarea
                id="draft-json-input"
                data-testid="draft-json-input"
                rows={10}
                value={jsonText}
                onChange={(e) => onChangeJsonText(e.target.value)}
              />
            </div>

            {importError && (
              <div className="banner banner-error">
                <span className="wrap-anywhere">{importError}</span>
              </div>
            )}

            <div className="row-wrap">
              <button
                type="submit"
                className="btn-primary"
                data-testid="btn-import-draft-json"
                disabled={importing}
              >
                {importing ? '正在导入…' : '导入并校验门禁'}
              </button>
            </div>
          </form>
        ) : (
          <form className="form-grid" onSubmit={onSubmitArchive}>
            <div className="field-group">
              <label className="field-label" htmlFor="modal-draft-archive-title">
                草稿名称（可选）
              </label>
              <input
                id="modal-draft-archive-title"
                type="text"
                value={importTitle}
                onChange={(e) => onChangeImportTitle(e.target.value)}
                placeholder="如：外部导出包导入"
              />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="modal-draft-archive-file">
                选择导出包 (.zip / .json)
              </label>
              <input
                id="modal-draft-archive-file"
                type="file"
                accept=".zip,.json"
                onChange={(e) => onChangeArchiveFile(e.target.files?.[0] ?? null)}
              />
            </div>
            {importError && (
              <div className="banner banner-error">
                <span className="wrap-anywhere">{importError}</span>
              </div>
            )}
            <div className="row-wrap">
              <button type="submit" className="btn-primary" disabled={importing}>
                {importing ? '正在上传导入…' : '上传并校验门禁'}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};
