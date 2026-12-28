import React from 'react';
import type {
  AtlasModuleFilterId,
  EntityType,
  StageFilterId,
  UnifiedTermItem,
} from '../../types/ontology';

export interface TreeRowItem {
  entity: EntityType;
  depth: number;
}

interface AtlasConceptTreePaneProps {
  allTermsCount: number;
  filteredTermsCount: number;
  filteredEntitiesCount: number;
  entityTreeRows: TreeRowItem[];
  filteredRelations: Array<UnifiedTermItem & { kind: 'relation' }>;
  filteredProperties: Array<UnifiedTermItem & { kind: 'attribute' }>;
  filteredParameters: Array<UnifiedTermItem & { kind: 'parameter' }>;
  activeCode: string | null;
  hasChildEntities: Set<string>;
  collapsedCodes: Set<string>;
  searchQuery: string;
  stageFilter: StageFilterId;
  atlasModuleFilter?: AtlasModuleFilterId;
  onSelectCode: (code: string) => void;
  onToggleCollapse: (code: string, e: React.MouseEvent) => void;
}

export const AtlasConceptTreePane: React.FC<AtlasConceptTreePaneProps> = ({
  allTermsCount,
  filteredTermsCount,
  filteredEntitiesCount,
  entityTreeRows,
  filteredRelations,
  filteredProperties,
  filteredParameters,
  activeCode,
  hasChildEntities,
  collapsedCodes,
  searchQuery,
  stageFilter,
  atlasModuleFilter = 'all',
  onSelectCode,
  onToggleCollapse,
}) => {
  return (
    <aside className="atlas-tree-panel" aria-label="概念目录">
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <strong>概念目录</strong>
        <span className="meta-text">
          {filteredTermsCount} / {allTermsCount}
        </span>
      </div>

      <div className="atlas-tree-scroll" data-testid="atlas-tree">
        <div className="tree-section-label">实体类型 ({filteredEntitiesCount})</div>
        {entityTreeRows.map(({ entity, depth }) => {
          const isSelected = activeCode === entity.code;
          const hasChildren = hasChildEntities.has(entity.code);
          const isCollapsed = collapsedCodes.has(entity.code);
          const isDeprecated = entity.lifecycle_status === 'deprecated';
          const showFoldToggle =
            hasChildren &&
            searchQuery.trim() === '' &&
            stageFilter === 'all' &&
            atlasModuleFilter === 'all';
          return (
            <button
              key={entity.code}
              type="button"
              data-code={entity.code}
              className={`tree-row ${isSelected ? 'is-selected' : ''} ${
                isDeprecated ? 'is-deprecated' : ''
              }`}
              title={`${entity.name} (${entity.code})`}
              style={{ paddingLeft: `${8 + Math.min(depth, 5) * 12}px` }}
              onClick={() => onSelectCode(entity.code)}
            >
              {showFoldToggle && (
                <span
                  role="button"
                  tabIndex={0}
                  className="tree-row-toggle"
                  aria-label={isCollapsed ? '展开子概念' : '收起子概念'}
                  onClick={(e) => onToggleCollapse(entity.code, e)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      onToggleCollapse(entity.code, e as unknown as React.MouseEvent);
                    }
                  }}
                >
                  {isCollapsed ? '+' : '−'}
                </span>
              )}
              <span className="tree-row-content">
                <span className="tree-row-name">{entity.name}</span>
                <span className="tree-row-code">{entity.code}</span>
              </span>
            </button>
          );
        })}

        {filteredRelations.length > 0 && (
          <>
            <div className="tree-section-label">关系类型 ({filteredRelations.length})</div>
            {filteredRelations.map((rel) => (
              <button
                key={rel.code}
                type="button"
                data-code={rel.code}
                className={`tree-row ${activeCode === rel.code ? 'is-selected' : ''} ${
                  rel.lifecycle_status === 'deprecated' ? 'is-deprecated' : ''
                }`}
                title={`${rel.name} (${rel.code})`}
                onClick={() => onSelectCode(rel.code)}
              >
                <span className="tree-row-content">
                  <span className="tree-row-name">{rel.name}</span>
                  <span className="tree-row-code">{rel.code}</span>
                </span>
              </button>
            ))}
          </>
        )}

        {filteredProperties.length > 0 && (
          <>
            <div className="tree-section-label">数据属性 ({filteredProperties.length})</div>
            {filteredProperties.map((prop) => (
              <button
                key={prop.code}
                type="button"
                data-code={prop.code}
                className={`tree-row ${activeCode === prop.code ? 'is-selected' : ''}`}
                title={`${prop.name} (${prop.code})`}
                onClick={() => onSelectCode(prop.code)}
              >
                <span className="tree-row-content">
                  <span className="tree-row-name">{prop.name}</span>
                  <span className="tree-row-code">{prop.code}</span>
                </span>
              </button>
            ))}
          </>
        )}

        {filteredParameters.length > 0 && (
          <>
            <div className="tree-section-label">指标目录 ({filteredParameters.length})</div>
            {filteredParameters.map((param) => (
              <button
                key={param.code}
                type="button"
                data-code={param.code}
                className={`tree-row ${activeCode === param.code ? 'is-selected' : ''}`}
                title={`${param.name} (${param.code})`}
                onClick={() => onSelectCode(param.code)}
              >
                <span className="tree-row-content">
                  <span className="tree-row-name">{param.name}</span>
                  <span className="tree-row-code">{param.code}</span>
                </span>
              </button>
            ))}
          </>
        )}

        {filteredTermsCount === 0 && (
          <div className="subtle-region" style={{ marginTop: '8px' }}>
            <p className="meta-text">当前筛选条件下没有匹配条目。</p>
          </div>
        )}
      </div>
    </aside>
  );
};
