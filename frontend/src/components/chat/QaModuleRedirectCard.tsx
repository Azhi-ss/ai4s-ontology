import React, { useId, useState } from 'react';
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

const MODULE_TOPIC_HINT: Record<AtlasModuleId, string> = {
  M1: '成分与配方细节',
  M2: '工艺细节',
  M3: '微观结构与组织细节',
  M4: '性能指标细节',
  M5: '服役与失效分析',
  M6: '检测仪器与表征手段',
  M7: '测试与表征流程',
  M8: '原始数据与检验判据',
};

const MODULE_FOCUS_SHORT: Record<AtlasModuleId, string> = {
  M1: '侧重材料化学成分、原料配比与牌号配方',
  M2: '侧重制备路线、温区曲线、装备与工艺参数',
  M3: '侧重晶体结构、相组成与多尺度显微组织',
  M4: '侧重力学、电化学与热学等本征性能指标',
  M5: '侧重在役老化、衰减、腐蚀与服役失效规律',
  M6: '侧重检测仪器、表征设备、传感器与分析模型',
  M7: '侧重取样制样、测试流程与表征实验步骤',
  M8: '侧重原始谱图、检验报告与验收合格判据',
};

function softenLegacyReason(raw?: string): string {
  const txt = (raw || '').trim();
  if (!txt) return '';
  return txt
    .replace(/超出了当前会话锁定的/g, '不在当前打开的')
    .replace(/当前会话锁定(?:范围)?/g, '当前打开的知识库')
    .replace(/职责边界/g, '内容侧重')
    .replace(/越界代答/g, '跨库展开')
    .replace(/待分流问题/g, '延伸问题');
}

export const QaModuleRedirectCard: React.FC<QaModuleRedirectCardProps> = ({
  spec,
  webSearchEnabled = false,
  onRedirectToQa,
  onRedirectToBuilder,
  onViewModuleInPanorama,
  onRetryExternalOnly,
}) => {
  const [expanded, setExpanded] = useState(false);
  const panelId = useId();
  const isMounted = spec.target_status === 'mounted';
  const targetMeta = ATLAS_V1_MODULE_MAP[spec.target_module_id];
  const targetModuleName = spec.target_module_name || targetMeta?.name || '目标知识库';
  const currentMeta = spec.current_module_id
    ? ATLAS_V1_MODULE_MAP[spec.current_module_id]
    : undefined;
  const currentLabel = spec.current_module_id
    ? `${spec.current_module_name || currentMeta?.name || '当前知识库'}`.trim()
    : '整域知识库';
  const domainLabel = spec.domain_name || spec.domain_id;
  const topicHint = MODULE_TOPIC_HINT[spec.target_module_id] || '相关内容';
  const currentFocus = spec.current_module_id
    ? MODULE_FOCUS_SHORT[spec.current_module_id]
    : '';
  const targetFocus = MODULE_FOCUS_SHORT[spec.target_module_id] || '';
  const cleanedReason = softenLegacyReason(spec.reason);

  const summaryHeadline = isMounted
    ? `完整${topicHint}可切至「${targetModuleName}」深挖`
    : `「${targetModuleName}」知识库尚未建立，可前往新建`;

  return (
    <section
      className={`qa-redirect-card ${isMounted ? 'is-mounted' : 'is-unbuilt'} ${
        expanded ? 'is-expanded' : 'is-collapsed'
      }`}
      data-testid="qa-redirect-card"
      data-target-status={spec.target_status}
      data-target-module={spec.target_module_id}
      data-expanded={expanded ? 'true' : 'false'}
      role="region"
      aria-label="关联知识库建议"
    >
      <div className="qa-redirect-bar">
        <button
          type="button"
          className="qa-redirect-bar-main"
          data-testid="qa-redirect-toggle"
          aria-expanded={expanded}
          aria-controls={panelId}
          onClick={() => setExpanded((prev) => !prev)}
        >
          <span className="qa-redirect-dot" aria-hidden="true" />
          <span className="qa-redirect-bar-text wrap-anywhere">
            <strong className="qa-redirect-bar-prefix">关联知识库建议</strong>
            <span className="qa-redirect-bar-sep" aria-hidden="true">
              ·
            </span>
            <span>{summaryHeadline}</span>
          </span>
        </button>

        <div className="qa-redirect-bar-right">
          {isMounted ? (
            <button
              type="button"
              className="qa-redirect-pill-cta"
              data-testid="qa-redirect-switch-qa"
              onClick={() => onRedirectToQa?.(spec)}
            >
              切换到 {targetModuleName} →
            </button>
          ) : (
            <button
              type="button"
              className="qa-redirect-pill-cta is-builder"
              data-testid="qa-redirect-goto-builder"
              onClick={() => onRedirectToBuilder?.(spec)}
            >
              去建 {targetModuleName} →
            </button>
          )}

          <button
            type="button"
            className="qa-redirect-chevron-btn"
            aria-expanded={expanded}
            aria-controls={panelId}
            aria-label={expanded ? '收起关联知识库说明' : '展开关联知识库说明'}
            onClick={() => setExpanded((prev) => !prev)}
          >
            <span className={`qa-redirect-chevron ${expanded ? 'is-open' : ''}`} aria-hidden="true">
              ▾
            </span>
          </button>
        </div>
      </div>

      {expanded && (
        <div
          id={panelId}
          className="qa-redirect-details"
          data-testid="qa-redirect-details"
        >
          <div className="qa-redirect-compare-grid">
            <div className="qa-redirect-compare-cell">
              <span className="qa-redirect-route-label">当前知识库</span>
              <strong className="wrap-anywhere">
                {domainLabel} · {currentLabel}
              </strong>
              {currentFocus && <span className="meta-text">{currentFocus}</span>}
            </div>
            <div className="qa-redirect-compare-cell is-target">
              <span className="qa-redirect-route-label">
                推荐知识库
                {isMounted &&
                typeof spec.target_term_count === 'number' &&
                spec.target_term_count > 0
                  ? ` · 已收录 ${spec.target_term_count} 项词条`
                  : isMounted
                    ? ' · 已就绪'
                    : ' · 尚未建库'}
              </span>
              <strong className="wrap-anywhere">
                {domainLabel} · {targetModuleName}
                {spec.target_version ? (
                  <span className="meta-text"> ({spec.target_version})</span>
                ) : null}
              </strong>
              {targetFocus && <span className="meta-text">{targetFocus}</span>}
            </div>
          </div>

          {cleanedReason && <p className="qa-redirect-reason">{cleanedReason}</p>}

          {spec.question && (
            <div className="qa-redirect-question-preview">
              <span>建议切过去继续查：{spec.question}</span>
            </div>
          )}

          <div className="qa-redirect-actions">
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
              在全景图中查看 {targetModuleName}
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
