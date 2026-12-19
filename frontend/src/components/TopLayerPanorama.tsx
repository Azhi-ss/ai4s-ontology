import React, { useState } from 'react';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type PanoramaViewMode,
} from '../types/atlasV1';
import { PanoramaMountedDomainsView } from './panorama/PanoramaMountedDomainsView';
import { PanoramaStandardsView } from './panorama/PanoramaStandardsView';

export interface TopLayerPanoramaProps {
  activeDomainId?: string;
  highlightModuleId?: AtlasModuleId | null;
  onSelectDomainAndAtlasModule?: (domainId: string, moduleId: AtlasModuleId) => void;
  onOpenQaForModule?: (domainId: string, moduleId: AtlasModuleId) => void;
  onOpenBuilderForModule?: (moduleId: AtlasModuleId, domainId?: string) => void;
  onClearHighlight?: () => void;
}

export const TopLayerPanorama: React.FC<TopLayerPanoramaProps> = ({
  activeDomainId,
  highlightModuleId = null,
  onSelectDomainAndAtlasModule,
  onOpenQaForModule,
  onOpenBuilderForModule,
  onClearHighlight,
}) => {
  const [viewMode, setViewMode] = useState<PanoramaViewMode>('mounted');

  const highlightedMeta = highlightModuleId
    ? ATLAS_V1_MODULE_MAP[highlightModuleId]
    : null;

  return (
    <section
      className="pano-v1-view"
      data-testid="panorama-view"
      aria-label="材料学顶层全景本体 V1.0"
    >
      <header className="pano-v1-header">
        <div className="pano-v1-header-meta">
          <span className="pano-v1-eyebrow">ONTOLOGY ATLAS / V1.0</span>
          <h1 className="pano-v1-title" data-testid="panorama-title">
            材料学顶层全景本体 V1.0
          </h1>
          <p className="pano-v1-subtitle">
            客观本体域 OnticDomain (C-PSPP)
            <span className="pano-v1-ortho-chip">⊥</span>
            认知观测域 EpistemicDomain
          </p>
        </div>

        <div className="pano-v1-header-actions">
          <div
            className="pano-segmented"
            role="tablist"
            aria-label="全景视图切换"
          >
            <button
              type="button"
              role="tab"
              data-testid="panorama-view-mounted"
              className={`pano-seg-btn${viewMode === 'mounted' ? ' is-active' : ''}`}
              aria-selected={viewMode === 'mounted'}
              onClick={() => setViewMode('mounted')}
            >
              已挂接领域图谱
            </button>
            <button
              type="button"
              role="tab"
              data-testid="panorama-view-standards"
              className={`pano-seg-btn${viewMode === 'standards' ? ' is-active' : ''}`}
              aria-selected={viewMode === 'standards'}
              onClick={() => setViewMode('standards')}
            >
              顶层标准关系对照
            </button>
          </div>
        </div>
      </header>

      {highlightedMeta && (
        <div
          className="pano-highlight-banner"
          data-testid="panorama-highlight-banner"
          role="status"
        >
          <span>
            已定位模块：
            <strong>
              {highlightedMeta.id} {highlightedMeta.name} ({highlightedMeta.en})
            </strong>
            {' — '}
            {highlightedMeta.shortDesc}
          </span>
          {onClearHighlight && (
            <button
              type="button"
              data-testid="panorama-clear-highlight"
              onClick={onClearHighlight}
            >
              取消高亮
            </button>
          )}
        </div>
      )}

      {viewMode === 'mounted' ? (
        <PanoramaMountedDomainsView
          activeDomainId={activeDomainId}
          highlightModuleId={highlightModuleId}
          onSelectDomainAndAtlasModule={onSelectDomainAndAtlasModule}
          onOpenQaForModule={onOpenQaForModule}
          onOpenBuilderForModule={onOpenBuilderForModule}
        />
      ) : (
        <PanoramaStandardsView highlightModuleId={highlightModuleId} />
      )}
    </section>
  );
};
