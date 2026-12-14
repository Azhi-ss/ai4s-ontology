import React from 'react';

export interface BuilderSlashCommandItem {
  id: 'search' | 'build' | 'refine';
  command: '/search' | '/build' | '/refine';
  shortLabel: string;
  description: string;
  placeholderArg: string;
}

export const BUILDER_SLASH_COMMAND_ITEMS: readonly BuilderSlashCommandItem[] = [
  {
    id: 'search',
    command: '/search',
    shortLabel: '搜文献',
    description: '四源检索并更新候选论文卡（不改草稿）',
    placeholderArg: '检索关键词或补充方向',
  },
  {
    id: 'build',
    command: '/build',
    shortLabel: '建初稿',
    description: '基于已勾选或已上传全文构建本体草稿',
    placeholderArg: '可选补充范围说明',
  },
  {
    id: 'refine',
    command: '/refine',
    shortLabel: '改草稿',
    description: '授权直接落刀原位增删改当前草稿',
    placeholderArg: '具体增删改指令',
  },
] as const;

export function getMatchingSlashCommands(input: string): BuilderSlashCommandItem[] {
  const trimmedLeft = input.replace(/^\s+/, '');
  if (!trimmedLeft.startsWith('/')) {
    return [];
  }
  if (/\s/.test(trimmedLeft)) {
    return [];
  }
  const token = trimmedLeft.toLowerCase();
  return BUILDER_SLASH_COMMAND_ITEMS.filter((item) => item.command.startsWith(token));
}

export function isIncompleteSlashPrefix(input: string): boolean {
  const trimmedLeft = input.replace(/^\s+/, '');
  if (!trimmedLeft.startsWith('/') || /\s/.test(trimmedLeft)) {
    return false;
  }
  const token = trimmedLeft.toLowerCase();
  const exact = BUILDER_SLASH_COMMAND_ITEMS.some((item) => item.command === token);
  if (exact) {
    return false;
  }
  return BUILDER_SLASH_COMMAND_ITEMS.some((item) => item.command.startsWith(token));
}

interface BuilderSlashCommandBarProps {
  input: string;
  activeIndex: number;
  disabled: boolean;
  onSelectCommand: (cmd: BuilderSlashCommandItem) => void;
}

export const BuilderSlashCommandBar: React.FC<BuilderSlashCommandBarProps> = ({
  input,
  activeIndex,
  disabled,
  onSelectCommand,
}) => {
  const matches = getMatchingSlashCommands(input);
  const showMenu = !disabled && matches.length > 0;
  const currentCmdMatch = input.trim().match(/^\/(search|build|refine)(?:\s|$)/i);
  const activeCmdId = currentCmdMatch ? currentCmdMatch[1].toLowerCase() : null;

  return (
    <div className="builder-slash-helper-wrap">
      {showMenu && (
        <div
          className="builder-slash-menu"
          data-testid="builder-slash-menu"
          role="listbox"
          aria-label="建本体斜杠命令补全"
        >
          {matches.map((item, idx) => {
            const isHighlighted = idx === activeIndex % matches.length;
            return (
              <button
                key={item.id}
                type="button"
                role="option"
                aria-selected={isHighlighted}
                data-testid={`slash-menu-option-${item.id}`}
                className={`builder-slash-menu-item ${isHighlighted ? 'is-highlighted' : ''}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  onSelectCommand(item);
                }}
              >
                <span className="code-id builder-slash-cmd-token">{item.command}</span>
                <span className="builder-slash-cmd-desc">{item.description}</span>
              </button>
            );
          })}
        </div>
      )}

      <div
        className="builder-slash-hints"
        data-testid="builder-slash-hints"
        role="toolbar"
        aria-label="快捷命令提示"
      >
        <div className="row-wrap">
          {BUILDER_SLASH_COMMAND_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              data-testid={`btn-slash-cmd-${item.id}`}
              className={`builder-slash-pill ${activeCmdId === item.id ? 'is-active' : ''}`}
              disabled={disabled}
              title={`${item.command} <${item.placeholderArg}>：${item.description}`}
              onClick={() => onSelectCommand(item)}
            >
              <span className="code-id">{item.command}</span>
              <span>{item.shortLabel}</span>
            </button>
          ))}
        </div>
        <span className="meta-text">普通对话默认只读探讨，确认或用 /refine 才改稿</span>
      </div>
    </div>
  );
};
