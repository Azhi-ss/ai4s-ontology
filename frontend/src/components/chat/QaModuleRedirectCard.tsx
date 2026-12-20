import React from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type QaModuleRedirectSpec,
} from '../../types/ontology';

export interface QaModuleRedirectCardProps {
  spec: QaModuleRedirectSpec;
  webSearchEnabled?: boolean;
  onRedirectToQa?: (spec: QaModuleRedirectSpec) => void;
  onRedirectToBuilder?: (spec: QaModuleRedirectSpec) => void;
  onViewModuleInPanorama?: (moduleId: AtlasModuleId) => void;
  onRetryExternalOnly?: (spec: QaModuleRedirectSpec) => void;
}

export const QaModuleRedirectCard: React.FC<QaModuleRedirectCardProps> = ({
  spec,
  webSearchEnabled = false,
  onRedirectToQa,
  onRedirectToBuilder,
  onViewModuleInPanorama,
  onRetryExternalOnly,
}) => {
  const isMounted = spec.target_status === 'mounted';
  const targetMeta = ATLAS_V1_MODULE_MAP[spec.target_module_id];
  const targetModuleName = spec.target_module_name || targetMeta?.name || spec.target_module_id;
  const currentMeta = spec.current_module_id
    ? ATLAS_V1_MODULE_MAP[spec.current_module_id]
    : undefined;
  const currentLabel = spec.current_module_id
    ? `${spec.current_module_id} ${spec.current_module_name || currentMeta?.name || ''}`.trim()
    : '全部模块 / 整域';
  const domainLabel = spec.domain_name || spec.domain_id;

  return (
    <section
      className={`qa-redirect-card ${isMounted ? 'is-mounted' : 'is-unbuilt'}`}
      data-testid="qa-redirect-card"
      data-target-status={spec.target_status}
      data-target-module={spec.target_module_id}
      role="region"
      aria-label="全景模块边界分流卡片"
    >
      <div className="qa-redirect-header">
        <span className="qa-redirect-eyebrow">
          <span>全景模块边界分流</span>
        </span>
        <div className="row-wrap">
          <span
            className={`qa-redirect-status-pill ${
              isMounted ? 'is-mounted' : 'is-unbuilt'
            }`}
          >
            {isMounted
              ? `已挂载${
                  typeof spec.target_term_count === 'number' && spec.target_term_count > 0
                    ? ` · ${spec.target_term_count} 术语`
                    : ''
                }`
              : '尚缺该模块图谱'}
          </span>
        </div>
      </div>

      <div className="qa-redirect-route">
        <span className="qa-redirect-route-node">
          <span className="qa-redirect-route-label">当前锁定：</span>
          <strong>
            {domainLabel} · {currentLabel}
          </strong>
        </span>
        <span className="qa-redirect-route-arrow" aria-hidden="true">
          →
        </span>
        <span className="qa-redirect-route-node">
          <span className="qa-redirect-route-label">归属模块：</span>
          <strong>
            {spec.target_module_id} {targetModuleName}
          </strong>
          {spec.target_version ? (
            <span className="meta-text">({spec.target_version})</span>
          ) : null}
        </span>
      </div>

      {spec.reason ? (
        <p className="qa-redirect-reason">{spec.reason}</p>
      ) : null}

      {spec.question ? (
        <div className="qa-redirect-question-preview">
          <span>待分流问题：{spec.question}</span>
        </div>
      ) : null}

      <div className="qa-redirect-actions">
        {isMounted ? (
          <button
            type="button"
            className="qa-redirect-btn-primary"
            data-testid="qa-redirect-switch-qa"
            onClick={() => onRedirectToQa?.(spec)}
          >
            切换到 {domainLabel} · {spec.target_module_id} {targetModuleName} 问答会话 →
          </button>
        ) : (
          <button
            type="button"
            className="qa-redirect-btn-builder"
            data-testid="qa-redirect-goto-builder"
            onClick={() => onRedirectToBuilder?.(spec)}
          >
            去建 {domainLabel} · {spec.target_module_id} {targetModuleName} 本体 →
          </button>
        )}

        {!isMounted &&
          spec.same_module_unbuilt &&
          webSearchEnabled &&
          onRetryExternalOnly && (
            <button
              type="button"
              className="qa-redirect-btn-secondary"
              data-testid="qa-redirect-external-only"
              onClick={() => onRetryExternalOnly(spec)}
            >
              仅检索外部公开资料参考
            </button>
          )}

        <button
          type="button"
          className="qa-redirect-btn-secondary"
          data-testid="qa-redirect-view-panorama"
          onClick={() => onViewModuleInPanorama?.(spec.target_module_id)}
        >
          在全景图中查看 {spec.target_module_id}
        </button>
      </div>
    </section>
  );
};
