import React, { useEffect, useMemo, useState } from 'react';

type LifecycleStatus = 'draft' | 'reviewed' | 'published' | 'landed';
type LifecycleFilter = 'all' | LifecycleStatus;

export interface LifecycleOverviewProps {
  onOpenAtlasDomain?: (domainId: string) => void;
}

interface LifecycleItem {
  id: string;
  status: LifecycleStatus;
  statusLabel: string;
  title: string;
  version: string;
  milestone: string;
  description: string;
  scope: string;
  domainId?: string;
}

const LIFECYCLE_ITEMS: LifecycleItem[] = [
  {
    id: 'steel-landed',
    status: 'landed',
    statusLabel: '项目已落地',
    title: '钢铁制备与工艺',
    version: 'v0.4',
    milestone: '项目应用',
    description: '已完成企业级知识图谱项目实践，支撑产线工艺问答与持续迭代。',
    scope: '产线工艺问答 · 持续迭代',
    domainId: 'steel',
  },
  {
    id: 'alu-published',
    status: 'published',
    statusLabel: '已发布',
    title: '铝合金制备与工艺',
    version: 'v1.0.0',
    milestone: '正式发布',
    description: '已发布正式版本，已接入全站图谱检索与知识问答调用。',
    scope: '图谱检索 · 知识问答',
    domainId: 'alu',
  },
  {
    id: 'lfp-reviewed',
    status: 'reviewed',
    statusLabel: '专家已审定',
    title: '磷酸铁锂（LFP）',
    version: 'v1.0.0',
    milestone: '专家复核',
    description: '内部领域专家已完成词项与关系复核，待确认正式发布。',
    scope: '词项复核 · 关系复核',
    domainId: 'lfp',
  },
  {
    id: 'leather-draft',
    status: 'draft',
    statusLabel: '草稿',
    title: '天然皮革制造与工艺',
    version: 'v0.1',
    milestone: '概念搭建',
    description: '已完成首轮文献抽取与核心概念搭建，待补充工艺边界。',
    scope: '文献抽取 · 工艺边界',
  },
];

const STATUS_OPTIONS: Array<{ value: LifecycleFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'draft', label: '草稿' },
  { value: 'reviewed', label: '专家已审定' },
  { value: 'published', label: '已发布' },
  { value: 'landed', label: '项目已落地' },
];

export const LifecycleOverview: React.FC<LifecycleOverviewProps> = ({ onOpenAtlasDomain }) => {
  const [filter, setFilter] = useState<LifecycleFilter>('all');
  const [selectedId, setSelectedId] = useState('steel-landed');

  const filteredItems = useMemo(
    () =>
      filter === 'all'
        ? LIFECYCLE_ITEMS
        : LIFECYCLE_ITEMS.filter((item) => item.status === filter),
    [filter],
  );

  const selectedItem =
    filteredItems.find((item) => item.id === selectedId) ?? filteredItems[0] ?? null;

  useEffect(() => {
    if (selectedItem && selectedItem.id !== selectedId) setSelectedId(selectedItem.id);
  }, [selectedId, selectedItem]);

  return (
    <section className="lifecycle-overview" aria-labelledby="lifecycle-overview-title">
      <div className="lifecycle-overview-header">
        <div>
          <span className="release-eyebrow">Ontology lifecycle</span>
          <h3 id="lifecycle-overview-title">本体生命周期总览</h3>
          <p>从草稿沉淀到项目应用，快速查看各领域当前所处阶段。</p>
        </div>
        <div className="lifecycle-filter-tabs" role="tablist" aria-label="筛选生命周期状态">
          {STATUS_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              role="tab"
              aria-selected={filter === option.value}
              className={filter === option.value ? 'is-active' : ''}
              onClick={() => setFilter(option.value)}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>

      <div className="lifecycle-overview-body">
        <nav className="lifecycle-item-list" aria-label="本体生命周期条目">
          <div className="lifecycle-list-caption">生命周期（{filteredItems.length}）</div>
          {filteredItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`lifecycle-item ${selectedItem?.id === item.id ? 'is-selected' : ''}`}
              aria-current={selectedItem?.id === item.id ? 'true' : undefined}
              onClick={() => setSelectedId(item.id)}
            >
              <span className={`lifecycle-status lifecycle-status-${item.status}`}>
                {item.statusLabel}
              </span>
              <strong>{item.title}</strong>
              <span className="lifecycle-item-version">{item.version}</span>
            </button>
          ))}
        </nav>

        {selectedItem ? (
          <article className="lifecycle-detail" aria-live="polite">
            <div className="lifecycle-detail-heading">
              <div>
                <span className={`lifecycle-status lifecycle-status-${selectedItem.status}`}>
                  {selectedItem.statusLabel}
                </span>
                <h4>{selectedItem.title}</h4>
              </div>
              <span className="lifecycle-version">{selectedItem.version}</span>
            </div>
            <p className="lifecycle-detail-description">{selectedItem.description}</p>
            <div className="lifecycle-detail-facts">
              <div>
                <span>阶段里程碑</span>
                <strong>{selectedItem.milestone}</strong>
              </div>
              <div>
                <span>关键规模 / 应用</span>
                <strong>{selectedItem.scope}</strong>
              </div>
            </div>
            <div className="lifecycle-detail-actions">
              {selectedItem.domainId && onOpenAtlasDomain ? (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => onOpenAtlasDomain(selectedItem.domainId!)}
                >
                  查看本体图谱
                </button>
              ) : (
                <span className="meta-text">当前处于知识准备阶段</span>
              )}
            </div>
          </article>
        ) : (
          <p className="meta-text lifecycle-empty-state">当前筛选没有匹配条目。</p>
        )}
      </div>
    </section>
  );
};
