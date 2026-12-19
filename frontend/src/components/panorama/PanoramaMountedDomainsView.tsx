import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient } from '../../api/client';
import {
  EPISTEMIC_MODULE_IDS,
  ONTIC_MODULE_IDS,
} from '../../panorama/ontologyAtlasV1Model';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type PanoramaCoverageResponse,
  type PanoramaModuleCoverageItem,
} from '../../types/atlasV1';

interface PanoramaMountedDomainsViewProps {
  activeDomainId?: string;
  highlightModuleId?: AtlasModuleId | null;
  onSelectDomainAndAtlasModule?: (domainId: string, moduleId: AtlasModuleId) => void;
  onOpenQaForModule?: (domainId: string, moduleId: AtlasModuleId) => void;
  onOpenBuilderForModule?: (moduleId: AtlasModuleId, domainId?: string) => void;
}

export const PanoramaMountedDomainsView: React.FC<PanoramaMountedDomainsViewProps> = ({
  activeDomainId,
  highlightModuleId = null,
  onSelectDomainAndAtlasModule,
  onOpenQaForModule,
  onOpenBuilderForModule,
}) => {
  const [coverage, setCoverage] = useState<PanoramaCoverageResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const moduleRefs = useRef<Partial<Record<AtlasModuleId, HTMLDivElement | null>>>({});

  const loadCoverage = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getPanoramaCoverage();
      setCoverage(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : '加载全景图谱覆盖信息失败，请稍后重试。',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCoverage();
  }, [loadCoverage]);

  useEffect(() => {
    if (!highlightModuleId || loading) return;
    const el = moduleRefs.current[highlightModuleId];
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [highlightModuleId, loading, coverage]);

  if (loading && !coverage) {
    return (
      <div
        className="pano-state-panel"
        data-testid="panorama-mounted-loading"
        aria-busy="true"
      >
        <p className="meta-text">正在加载已挂接材料领域图谱覆盖信息…</p>
      </div>
    );
  }

  if (error && !coverage) {
    return (
      <div
        className="pano-state-panel"
        data-testid="panorama-mounted-error"
        role="alert"
      >
        <strong style={{ color: 'var(--danger)' }}>未能获取全景覆盖数据</strong>
        <p className="meta-text">{error}</p>
        <button type="button" onClick={() => void loadCoverage()}>
          重新加载
        </button>
      </div>
    );
  }

  const byModuleId = new Map<AtlasModuleId, PanoramaModuleCoverageItem>();
  for (const item of coverage?.modules ?? []) {
    byModuleId.set(item.module_id, item);
  }

  const getModuleItem = (moduleId: AtlasModuleId): PanoramaModuleCoverageItem => {
    const found = byModuleId.get(moduleId);
    if (found) return found;
    const meta = ATLAS_V1_MODULE_MAP[moduleId];
    return {
      module_id: moduleId,
      module_name: meta.name,
      module_en: meta.en,
      domain: meta.domain,
      short_desc: meta.shortDesc,
      mounted_count: 0,
      cards: [],
      is_unbuilt: true,
    };
  };

  const renderModuleFrame = (moduleId: AtlasModuleId) => {
    const mod = getModuleItem(moduleId);
    const meta = ATLAS_V1_MODULE_MAP[moduleId];
    const isOntic = mod.domain === 'ontic';
    const isHighlighted = highlightModuleId === moduleId;

    return (
      <article
        key={moduleId}
        ref={(node) => {
          moduleRefs.current[moduleId] = node as HTMLDivElement | null;
        }}
        className={`pano-module-box ${isOntic ? 'is-ontic' : 'is-epistemic'}${
          isHighlighted ? ' is-highlighted' : ''
        }`}
        data-module={moduleId}
        data-testid={`panorama-module-${moduleId}`}
      >
        <header className="pano-module-head">
          <div className="pano-module-title-row">
            <div className="pano-module-name-group">
              <span
                className={`pano-module-badge ${isOntic ? 'is-ontic' : 'is-epistemic'}`}
              >
                {moduleId}
              </span>
              <h3 className="pano-module-title">{mod.module_name}</h3>
            </div>
            <span
              className={`pano-count-badge ${
                mod.mounted_count > 0 ? 'is-mounted' : 'is-unbuilt'
              }`}
              data-testid={`panorama-module-count-${moduleId}`}
            >
              {mod.mounted_count > 0
                ? `已挂接 ${mod.mounted_count} 个领域`
                : '未建空白'}
            </span>
          </div>
          <span className="pano-module-en">{mod.module_en}</span>
          <p className="pano-module-desc">{mod.short_desc || meta.shortDesc}</p>
        </header>

        <div className="pano-mounted-list">
          {mod.is_unbuilt || mod.cards.length === 0 ? (
            <div
              className="pano-unbuilt-box"
              data-testid={`panorama-module-empty-${moduleId}`}
            >
              <span className="pano-unbuilt-title">未建空白 · 待挂接领域图谱</span>
              <span className="pano-unbuilt-desc">{meta.blankSummary}</span>
            </div>
          ) : (
            mod.cards.map((card) => {
              const isCurrentDomain = Boolean(
                activeDomainId && card.domain_id === activeDomainId,
              );
              const topTerms = (card.top_terms ?? []).slice(0, 4);
              return (
                <div
                  key={`${card.domain_id}-${card.module_id}`}
                  className="pano-domain-card"
                  data-testid={`panorama-card-${card.domain_id}-${card.module_id}`}
                  style={
                    isCurrentDomain
                      ? { borderColor: 'var(--accent-border)' }
                      : undefined
                  }
                >
                  <div className="pano-card-head">
                    <strong className="pano-card-title">{card.domain_name}</strong>
                    <span className="pano-card-version" title="绑定发布版本">
                      {card.version}
                    </span>
                  </div>

                  <div className="pano-card-metrics" aria-label="图谱规模指标">
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.entity_count}</span>
                      <span className="pano-metric-label">实体</span>
                    </div>
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.relation_count}</span>
                      <span className="pano-metric-label">关系</span>
                    </div>
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.parameter_count}</span>
                      <span className="pano-metric-label">参数</span>
                    </div>
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.document_count}</span>
                      <span className="pano-metric-label">文献</span>
                    </div>
                  </div>

                  {topTerms.length > 0 && (
                    <div className="pano-card-terms">
                      {topTerms.map((termLabel) => (
                        <span
                          key={termLabel}
                          className="pano-term-chip"
                          title={termLabel}
                        >
                          {termLabel}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="pano-card-actions">
                    <button
                      type="button"
                      className="pano-card-btn is-primary-subtle"
                      data-testid={`panorama-card-atlas-${card.domain_id}-${card.module_id}`}
                      onClick={() =>
                        onSelectDomainAndAtlasModule?.(card.domain_id, card.module_id)
                      }
                    >
                      查看图谱
                    </button>
                    <button
                      type="button"
                      className="pano-card-btn"
                      data-testid={`panorama-card-qa-${card.domain_id}-${card.module_id}`}
                      onClick={() =>
                        onOpenQaForModule?.(card.domain_id, card.module_id)
                      }
                    >
                      锁定问答
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <button
          type="button"
          className="pano-create-module-btn"
          data-testid={`panorama-create-module-${moduleId}`}
          onClick={() => onOpenBuilderForModule?.(moduleId)}
        >
          + 在此模块新建材料本体
        </button>
      </article>
    );
  };

  return (
    <div className="pano-canvas-shell" data-testid="panorama-mounted-view">
      <div className="pano-band-head">
        <h2 className="pano-band-title is-ontic">
          客观本体域 · OnticDomain (C-PSPP)
        </h2>
        <span className="pano-band-meta">
          材料客观演化的五个独立坐标（唯一坐标键 = 材料/领域 × 模块）
        </span>
      </div>

      <section className="pano-row-ontic" aria-label="客观本体域已挂接图谱">
        {ONTIC_MODULE_IDS.map(renderModuleFrame)}
      </section>

      <div className="pano-ortho-divider" role="separator">
        <div className="pano-ortho-line" />
        <div className="pano-ortho-pill">
          <span className="pano-ortho-symbol">⊥</span>
          <span>
            正交观测边界：认知观测域不改变客观材料演化事实，仅对其进行方法观测与数据表征
          </span>
        </div>
      </div>

      <div className="pano-band-head">
        <h2 className="pano-band-title is-epistemic">
          认知观测域 · EpistemicDomain
        </h2>
        <span className="pano-band-meta">
          表征工具、实验/仿真活动与溯源观测数据
        </span>
      </div>

      <section className="pano-row-epistemic" aria-label="认知观测域已挂接图谱">
        {EPISTEMIC_MODULE_IDS.map(renderModuleFrame)}
      </section>
    </div>
  );
};
