import type { TermKind, UnifiedTermItem } from '../../types/ontology';
import { stripModulePrefix } from '../termHelpers';
import type {
  AtlasG6EdgeMeta,
  AtlasG6GraphResult,
  AtlasG6NodeMeta,
} from '../atlasG6GraphBuilder';

const KIND_LABELS: Record<TermKind, string> = {
  entity: '实体类型',
  relation: '关系类型',
  attribute: '数据属性',
  parameter: '参数与指标',
};

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function renderAtlasTooltipHtml(
  elementId: string,
  graphResult: AtlasG6GraphResult | null,
  termByCode: ReadonlyMap<string, UnifiedTermItem>,
): string {
  if (!elementId || !graphResult) return '';

  const nodeMeta: AtlasG6NodeMeta | undefined = graphResult.nodeMetaById.get(elementId);
  if (nodeMeta) {
    const cleanName = stripModulePrefix(nodeMeta.name) || nodeMeta.name;
    const cleanModule = stripModulePrefix(nodeMeta.module);
    const directCount =
      nodeMeta.hiddenDirectChildCount ?? nodeMeta.hiddenDescendantCount;
    if (nodeMeta.isVirtualModule) {
      const hint = nodeMeta.isCollapsed
        ? `直属下一层实体 ${directCount} 个（双击原地展开）`
        : '单击聚焦本分区 · 双击收起下层节点';
      return `
        <div style="font-weight:700;margin-bottom:2px;">分区主核 · ${escapeHtml(cleanName)}</div>
        <div style="font-size:12px;color:var(--accent);">${escapeHtml(hint)}</div>
      `;
    }
    const term = termByCode.get(nodeMeta.code);
    const kindText = term ? KIND_LABELS[term.kind] : '本体节点';
    const defText = term?.definition
      ? term.definition.length > 78
        ? `${term.definition.slice(0, 78)}…`
        : term.definition
      : '';
    const foldHint =
      graphResult.mode === 'entity' && nodeMeta.hasFoldableChildren
        ? nodeMeta.isCollapsed
          ? `<div style="margin-top:4px;font-size:11.5px;color:var(--accent);font-weight:600;">直属下一层实体 ${directCount} 个 · 双击展开下一层</div>`
          : `<div style="margin-top:4px;font-size:11.5px;color:var(--text-tertiary);">双击可收起下属子类</div>`
        : '';
    return `
      <div style="font-weight:700;color:var(--text-primary);margin-bottom:2px;">${escapeHtml(cleanName)}</div>
      <div style="font-size:11.5px;color:var(--text-tertiary);">${escapeHtml(kindText)} · ${escapeHtml(nodeMeta.code)}${cleanModule ? ` · ${escapeHtml(cleanModule)}` : ''}</div>
      ${defText ? `<div style="margin-top:4px;font-size:12px;color:var(--text-secondary);line-height:1.45;">${escapeHtml(defText)}</div>` : ''}
      ${foldHint}
    `;
  }

  const edgeMeta: AtlasG6EdgeMeta | undefined = graphResult.edgeMetaById.get(elementId);
  if (edgeMeta) {
    const sName = graphResult.nodeMetaById.get(edgeMeta.source)?.name ?? edgeMeta.source;
    const tName = graphResult.nodeMetaById.get(edgeMeta.target)?.name ?? edgeMeta.target;
    if (edgeMeta.isRollup && edgeMeta.rollupSummary) {
      const summary = edgeMeta.rollupSummary;
      const sampleHtml = summary.sampleTriples
        .map(
          (sp) =>
            `<div style="font-size:11.5px;color:var(--text-secondary);">· ${escapeHtml(sp.srcName)} —[${escapeHtml(sp.relName)}]→ ${escapeHtml(sp.tgtName)}</div>`,
        )
        .join('');
      return `
        <div style="font-weight:700;margin-bottom:3px;">${escapeHtml(sName)} → ${escapeHtml(tName)}（汇总 ${summary.count} 条跨树关系）</div>
        <div style="margin-top:3px;display:flex;flex-direction:column;gap:2px;">${sampleHtml}</div>
      `;
    }
    return `
      <div style="font-weight:600;color:var(--text-primary);">${escapeHtml(sName)} → ${escapeHtml(tName)}</div>
      <div style="font-size:11.5px;color:var(--text-tertiary);margin-top:2px;">${escapeHtml(edgeMeta.label)}${edgeMeta.inherited ? '（继承自上位类）' : ''}</div>
    `;
  }

  return '';
}
