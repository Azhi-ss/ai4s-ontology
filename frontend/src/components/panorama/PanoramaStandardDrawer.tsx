import React, { useEffect } from 'react';
import {
  STANDARD_META,
  type AtlasBlankZone,
  type AtlasStandardEntity,
  type AtlasStandardRelation,
} from '../../panorama/ontologyAtlasV1Model';
import { ATLAS_V1_MODULE_MAP } from '../../types/atlasV1';

export type PanoramaDrawerSelection =
  | { kind: 'entity'; entity: AtlasStandardEntity }
  | { kind: 'blank'; blank: AtlasBlankZone };

interface PanoramaStandardDrawerProps {
  selection: PanoramaDrawerSelection | null;
  activeRelations: AtlasStandardRelation[];
  onClose: () => void;
}

export const PanoramaStandardDrawer: React.FC<PanoramaStandardDrawerProps> = ({
  selection,
  activeRelations,
  onClose,
}) => {
  useEffect(() => {
    if (!selection) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [selection, onClose]);

  if (!selection) return null;

  const isEntity = selection.kind === 'entity';
  const moduleMeta = isEntity
    ? ATLAS_V1_MODULE_MAP[selection.entity.moduleId]
    : ATLAS_V1_MODULE_MAP[selection.blank.moduleId];
  const domainLabel =
    moduleMeta?.domain === 'epistemic'
      ? '认知观测域 EpistemicDomain'
      : '客观本体域 OnticDomain (C-PSPP)';

  const relatedEdges = isEntity
    ? activeRelations.filter(
        (rel) => rel.from === selection.entity.id || rel.to === selection.entity.id,
      )
    : [];

  const stdMeta = isEntity ? STANDARD_META[selection.entity.std] : null;

  return (
    <div
      className="pano-drawer-backdrop"
      role="presentation"
      onClick={onClose}
    >
      <aside
        className="pano-std-drawer"
        data-testid="panorama-std-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={isEntity ? selection.entity.title : selection.blank.title}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="pano-drawer-head">
          <div className="pano-drawer-head-main">
            {isEntity && stdMeta ? (
              <span
                className="pano-drawer-tag"
                style={{
                  backgroundColor: stdMeta.bgVar,
                  color: stdMeta.colorVar,
                  borderColor: stdMeta.borderVar,
                }}
              >
                标准复用 · {stdMeta.label}
              </span>
            ) : (
              <span className="pano-drawer-tag is-blank">无法复用 · 留白待自建</span>
            )}
            <h3 className="pano-drawer-title">
              {isEntity ? selection.entity.title : selection.blank.title}
            </h3>
            <p className="pano-drawer-curie">
              {isEntity
                ? selection.entity.curie
                : 'Self-Build Required (No 100% Aligned Standard)'}
            </p>
          </div>
          <button
            type="button"
            className="pano-drawer-close-btn"
            data-testid="panorama-std-drawer-close"
            onClick={onClose}
            aria-label="关闭详情"
          >
            关闭
          </button>
        </div>

        <div className="pano-drawer-body">
          <div className="pano-drawer-card">
            <span className="pano-drawer-card-label">标准来源 / 归属模块与域</span>
            <p className="pano-drawer-card-text">
              {selection.kind === 'entity' && stdMeta
                ? `${stdMeta.fullLabel} · ${selection.entity.moduleLabel}`
                : selection.kind === 'blank'
                  ? `归属模块：${selection.blank.moduleDisplay}`
                  : ''}
            </p>
            <span className="meta-text">{domainLabel}</span>
          </div>

          <div className="pano-drawer-card">
            <span className="pano-drawer-card-label">
              {isEntity ? '在 8 大模块骨架中的定位' : '为什么留白 & 需要自建什么'}
            </span>
            <p className="pano-drawer-card-text">
              {isEntity ? selection.entity.desc : selection.blank.desc}
            </p>
          </div>

          {moduleMeta && (
            <div className="pano-drawer-card">
              <span className="pano-drawer-card-label">模块职责边界</span>
              <p className="pano-drawer-card-text">{moduleMeta.boundarySummary}</p>
              <span className="meta-text">{moduleMeta.negativeBoundary}</span>
            </div>
          )}

          {isEntity && (
            <div className="pano-drawer-card">
              <span className="pano-drawer-card-label">
                已对齐的标准关系 ({relatedEdges.length})
              </span>
              {relatedEdges.length === 0 ? (
                <p className="meta-text">
                  当前视图下作为独立标准类引入，供行业层直接引用。
                </p>
              ) : (
                <div className="pano-drawer-rel-list">
                  {relatedEdges.map((rel) => {
                    const isOutbound = rel.from === selection.entity.id;
                    return (
                      <div
                        key={`${rel.from}-${rel.label}-${rel.to}`}
                        className="pano-drawer-rel-row"
                      >
                        <span className="pano-drawer-rel-dir">
                          {isOutbound ? '出边' : '入边'}
                        </span>
                        <span>{rel.from}</span>
                        <span
                          className="pano-drawer-rel-label"
                          style={{ color: rel.colorVar }}
                        >
                          — {rel.label} →
                        </span>
                        <span>{rel.to}</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
};
