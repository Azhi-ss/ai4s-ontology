import React, { useEffect } from 'react';
import { ChromeIconButton, CloseModalIcon } from '../common/ChromeIconButtons';
import {
  STANDARD_META,
  TOP_LEVEL_MODULE_RELATIONS,
  getModuleSlotEntities,
  type AtlasStandardEntity,
  type AtlasStandardRelation,
} from '../../panorama/ontologyAtlasV1Model';
import { ATLAS_V1_MODULE_MAP, type AtlasModuleId } from '../../types/atlasV1';

export type PanoramaDrawerSelection =
  | { kind: 'entity'; entity: AtlasStandardEntity }
  | { kind: 'module'; moduleId: AtlasModuleId };

interface PanoramaStandardDrawerProps {
  selection: PanoramaDrawerSelection | null;
  activeRelations: AtlasStandardRelation[];
  onClose: () => void;
  onSelectEntity?: (entity: AtlasStandardEntity) => void;
}

export const PanoramaStandardDrawer: React.FC<PanoramaStandardDrawerProps> = ({
  selection,
  activeRelations,
  onClose,
  onSelectEntity,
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
  const moduleId: AtlasModuleId = isEntity
    ? selection.entity.moduleId
    : selection.moduleId;
  const moduleMeta = ATLAS_V1_MODULE_MAP[moduleId];
  const domainLabel =
    moduleMeta?.domain === 'epistemic'
      ? '认知观测域 EpistemicDomain'
      : '客观本体域 OnticDomain (C-PSPP)';

  const relatedEdges = isEntity
    ? activeRelations.filter(
        (rel) => rel.from === selection.entity.id || rel.to === selection.entity.id,
      )
    : [];

  const moduleRelations = !isEntity
    ? TOP_LEVEL_MODULE_RELATIONS.filter(
        (rel) => rel.from === moduleId || rel.to === moduleId,
      )
    : [];
  const moduleEntities = !isEntity ? getModuleSlotEntities(moduleId, 'chameo') : [];
  const stdMeta = isEntity ? STANDARD_META[selection.entity.std] : null;
  const dialogTitle = isEntity
    ? selection.entity.title
    : moduleMeta
      ? `${moduleMeta.name} (${moduleMeta.en})`
      : moduleId;

  return (
    <div
      className="pano-drawer-backdrop"
      role="presentation"
      onClick={onClose}
    >
      <aside
        className="pano-std-drawer"
        data-testid="panorama-std-drawer"
        data-selection-kind={selection.kind}
        role="dialog"
        aria-modal="true"
        aria-label={dialogTitle}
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
              <span className="pano-drawer-tag pano-drawer-module-tag">
                顶层骨架模块 · {moduleMeta?.name ?? '核心分区'}
              </span>
            )}
            <h3 className="pano-drawer-title">
              {isEntity ? selection.entity.title : moduleMeta?.name ?? moduleId}
            </h3>
            <p className="pano-drawer-curie">
              {isEntity ? selection.entity.curie : moduleMeta?.en ?? ''}
            </p>
          </div>
          <ChromeIconButton
            data-testid="panorama-std-drawer-close"
            label="关闭详情"
            icon={<CloseModalIcon size={16} />}
            onClick={onClose}
          />
        </div>

        <div className="pano-drawer-body">
          {isEntity ? (
            <>
              <div className="pano-drawer-card">
                <span className="pano-drawer-card-label">标准来源 / 归属模块与域</span>
                <p className="pano-drawer-card-text">
                  {stdMeta ? `${stdMeta.fullLabel} · ${selection.entity.moduleLabel}` : ''}
                </p>
                <span className="meta-text">{domainLabel}</span>
              </div>

              <div className="pano-drawer-card">
                <span className="pano-drawer-card-label">
                  在 8 大模块骨架中的定位
                </span>
                <p className="pano-drawer-card-text">
                  {selection.entity.desc}
                </p>
              </div>
            </>
          ) : (
            <div className="pano-drawer-card">
              <span className="pano-drawer-card-label">所属顶层语义域</span>
              <p className="pano-drawer-card-text">{domainLabel}</p>
            </div>
          )}

          {moduleMeta && (
            <div className="pano-drawer-card">
              <span className="pano-drawer-card-label">模块职责边界</span>
              <p className="pano-drawer-card-text">{moduleMeta.boundarySummary}</p>
              <span className="meta-text">{moduleMeta.negativeBoundary}</span>
            </div>
          )}

          {isEntity ? (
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
          ) : (
            <>
              <div className="pano-drawer-card">
                <span className="pano-drawer-card-label">
                  顶层模块间标准关系 ({moduleRelations.length})
                </span>
                {moduleRelations.length === 0 ? (
                  <p className="meta-text">当前模块为骨架独立节点。</p>
                ) : (
                  <div className="pano-drawer-rel-list">
                    {moduleRelations.map((rel) => {
                      const isOutbound = rel.from === moduleId;
                      const fromName = ATLAS_V1_MODULE_MAP[rel.from]?.name ?? rel.from;
                      const toName = ATLAS_V1_MODULE_MAP[rel.to]?.name ?? rel.to;
                      return (
                        <div
                          key={`${rel.from}-${rel.label}-${rel.to}`}
                          className="pano-drawer-rel-row"
                        >
                          <span className="pano-drawer-rel-dir">
                            {isOutbound ? '出边' : '入边'}
                          </span>
                          <span>{fromName}</span>
                          <span className="pano-drawer-rel-label">
                            — {rel.label} →
                          </span>
                          <span>{toName}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="pano-drawer-card">
                <span className="pano-drawer-card-label">
                  本模块对齐的国际标准核心实体 ({moduleEntities.length})
                </span>
                {moduleEntities.length === 0 ? (
                  <p className="meta-text">本模块暂无预置外部标准复用实体。</p>
                ) : (
                  <div className="pano-drawer-entity-list">
                    {moduleEntities.map((ent) => {
                      const entStd = STANDARD_META[ent.std];
                      return (
                        <button
                          key={ent.id}
                          type="button"
                          className="pano-drawer-entity-btn"
                          style={{ borderLeftColor: entStd.colorVar }}
                          onClick={() => onSelectEntity?.(ent)}
                        >
                          <span className="pano-drawer-entity-title">{ent.title}</span>
                          <span className="pano-drawer-entity-curie">{ent.curie}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </aside>
    </div>
  );
};
