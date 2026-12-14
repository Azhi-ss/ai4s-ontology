export interface QaSlashCommandItem {
  id: 'explain' | 'relations' | 'compare' | 'evidence';
  command: '/explain' | '/relations' | '/compare' | '/evidence';
  shortLabel: string;
  description: string;
  placeholderArg: string;
  buildQuestion: (argument: string) => string;
}

export const QA_SLASH_COMMAND_ITEMS: readonly QaSlashCommandItem[] = [
  {
    id: 'explain',
    command: '/explain',
    shortLabel: '概念释义',
    description: '查看定义、所属模块、关键属性与依据',
    placeholderArg: '概念名称',
    buildQuestion: (argument) =>
      `请解释「${argument}」在本体中的定义、所属模块与关键属性，并附上定义依据。`,
  },
  {
    id: 'relations',
    command: '/relations',
    shortLabel: '关系梳理',
    description: '梳理概念关系、方向与对应依据',
    placeholderArg: '概念名称',
    buildQuestion: (argument) =>
      `请梳理「${argument}」与其他概念的关系，说明关系类型、方向及对应依据。`,
  },
  {
    id: 'compare',
    command: '/compare',
    shortLabel: '概念对比',
    description: '对比定义、属性、关系与适用场景',
    placeholderArg: '要对比的概念，如 A 与 B',
    buildQuestion: (argument) =>
      `请对比${argument}，从定义、关键属性、概念关系和适用场景说明异同，并附依据。`,
  },
  {
    id: 'evidence',
    command: '/evidence',
    shortLabel: '原文依据',
    description: '回答问题并优先给出原文引句与出处',
    placeholderArg: '需要核查原文依据的问题',
    buildQuestion: (argument) =>
      `请回答：${argument}\n请优先引用原文片段，注明来源、位置与 DOI（如有），不要只给结论。`,
  },
] as const;

export function getMatchingQaSlashCommands(input: string): QaSlashCommandItem[] {
  const token = input.trimStart().toLowerCase();
  if (!token.startsWith('/') || /\s/.test(token)) return [];
  return QA_SLASH_COMMAND_ITEMS.filter((item) => item.command.startsWith(token));
}

export function isIncompleteQaSlashPrefix(input: string): boolean {
  const token = input.trimStart().toLowerCase();
  return (
    getMatchingQaSlashCommands(input).length > 0 &&
    !QA_SLASH_COMMAND_ITEMS.some((item) => item.command === token)
  );
}

export function parseQaSlashCommand(input: string):
  | { command: QaSlashCommandItem; argument: string }
  | null {
  const match = input.trim().match(/^\/([a-z]+)(?:\s+([\s\S]*))?$/i);
  if (!match) return null;
  const command = QA_SLASH_COMMAND_ITEMS.find(
    (item) => item.command === `/${match[1].toLowerCase()}`,
  );
  if (!command) return null;
  return { command, argument: (match[2] ?? '').trim() };
}
