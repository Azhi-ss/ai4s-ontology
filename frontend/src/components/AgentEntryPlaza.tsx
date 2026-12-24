import React from 'react';
import type { AgentModeId } from '../types/ontology';
import '../styles/agent-entry-plaza.css';

interface AgentEntryPlazaProps {
  onEnterAgent: (mode: AgentModeId) => void;
}

const QaIcon = () => (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.7"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M20 15a3 3 0 0 1-3 3H9l-5 3v-6a3 3 0 0 1-1-2V7a3 3 0 0 1 3-3h11a3 3 0 0 1 3 3Z" />
    <path d="M9.6 9a2.4 2.4 0 0 1 4.7.7c0 1.8-2.3 2-2.3 3.3" />
    <path d="M12 15.5h.01" />
  </svg>
);

const BuilderIcon = () => (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.7"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <rect x="9" y="3" width="6" height="6" rx="1.5" />
    <rect x="3" y="15" width="6" height="6" rx="1.5" />
    <rect x="15" y="15" width="6" height="6" rx="1.5" />
    <path d="M12 9v3M6 15v-3h12v3" />
  </svg>
);

interface ReadyAgentSpec {
  mode: AgentModeId;
  index: string;
  title: string;
  description: string;
  chips: string[];
  tone: 'celadon' | 'copper';
}

const READY_AGENTS: ReadyAgentSpec[] = [
  {
    mode: 'builder',
    index: 'AGENT 01',
    title: '建本体',
    description:
      '通过自然语言协同抽取、修订与演化领域本体草稿，支持结构化出图与审阅入库。',
    chips: ['本体抽取', '修订演化', '出图入库'],
    tone: 'copper',
  },
  {
    mode: 'qa',
    index: 'AGENT 02',
    title: '知识问答',
    description:
      '基于当前领域已发布本体与文献证据，开展循证问答、机理推演与图谱联动。',
    chips: ['循证问答', '机理推演', '图谱联动'],
    tone: 'celadon',
  },
];

const PLANNED_AGENTS = [
  {
    title: '工艺优化',
    description: '工艺参数窗口推演与配方寻优。',
  },
  {
    title: '分子设计',
    description: '目标性质导向的分子结构生成与筛选。',
  },
  {
    title: '文献循证抽取',
    description: '批量论文结构化知识入库。',
  },
];

export const AgentEntryPlaza: React.FC<AgentEntryPlazaProps> = ({ onEnterAgent }) => (
  <section className="agent-plaza" data-testid="agent-entry-plaza" aria-label="智能体入口广场">
    <header className="agent-plaza-header">
      <span className="agent-plaza-eyebrow">DOMAIN AGENTS · 领域智能体</span>
      <h2 className="agent-plaza-title">选择智能体</h2>
      <p className="agent-plaza-subtitle">
        按任务选择对应智能体进入工作区；平台将持续沉淀更多领域智能体。
      </p>
    </header>

    <div className="agent-plaza-section">
      <div className="agent-plaza-section-head">
        <h3 className="agent-plaza-section-title">已就绪</h3>
        <span className="agent-plaza-section-meta">2 个核心智能体</span>
      </div>
      <div className="agent-plaza-grid is-ready">
        {READY_AGENTS.map((agent) => (
          <button
            key={agent.mode}
            type="button"
            className={`agent-plaza-card is-ready is-${agent.tone}`}
            data-testid={`agent-card-${agent.mode}`}
            onClick={() => onEnterAgent(agent.mode)}
          >
            <span className="agent-plaza-card-top">
              <span className="agent-plaza-card-index">{agent.index}</span>
              <span className="tag tag-success">可用</span>
            </span>
            <span className={`agent-plaza-card-icon is-${agent.tone}`}>
              {agent.mode === 'qa' ? <QaIcon /> : <BuilderIcon />}
            </span>
            <span className="agent-plaza-card-title">{agent.title}</span>
            <span className="agent-plaza-card-desc">{agent.description}</span>
            <span className="agent-plaza-card-chips">
              {agent.chips.map((chip) => (
                <span key={chip} className="agent-plaza-chip">
                  {chip}
                </span>
              ))}
            </span>
            <span className="agent-plaza-card-action">
              <span>进入工作区</span>
              <span className="agent-plaza-card-arrow" aria-hidden="true">
                →
              </span>
            </span>
          </button>
        ))}
      </div>
    </div>

    <div className="agent-plaza-section">
      <div className="agent-plaza-section-head">
        <h3 className="agent-plaza-section-title">即将接入 · 生态规划</h3>
        <span className="agent-plaza-section-meta">规划中</span>
      </div>
      <div className="agent-plaza-grid is-planned">
        {PLANNED_AGENTS.map((agent) => (
          <article
            key={agent.title}
            className="agent-plaza-card is-planned"
            aria-disabled="true"
            data-testid={`agent-card-planned-${agent.title}`}
          >
            <span className="agent-plaza-card-top">
              <span className="agent-plaza-card-title is-planned">{agent.title}</span>
              <span className="tag">规划中</span>
            </span>
            <span className="agent-plaza-card-desc">{agent.description}</span>
          </article>
        ))}
      </div>
    </div>
  </section>
);
