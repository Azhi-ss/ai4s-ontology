const FENCED_BLOCK_RE = /```([A-Za-z0-9_-]*)\s*\n([\s\S]*?)```/g;

function cleanClaimMarkdown(raw: string): string {
  return raw
    .trim()
    .replace(/^(?:>+\s*|#{1,6}\s*|[-*•]\s*|\d+[.)、]\s*)+/, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\s*\[\d{1,2}\](?!\()/g, '')
    .replace(/^(?:核心论断|结论|要点)\s*[：:]\s*/, '')
    .replace(/\s+/g, ' ')
    .replace(/^[；;，,\s]+|[；;，,\s]+$/g, '');
}

/**
 * Extract the concise conclusion sentence from `answerContent` that cites `[refNum]`.
 */
export function extractClaimSentenceForRef(
  answerContent: string | undefined | null,
  refNum: number,
  maxChars = 120,
): string {
  const text = (answerContent ?? '').trim();
  if (!text || refNum < 1) return '';
  const refRe = new RegExp(`(?<!\\[)\\[${refNum}\\](?!\\()`);

  const prose = text.replace(FENCED_BLOCK_RE, '\n');
  for (const rawLine of prose.split('\n')) {
    const line = rawLine.trim();
    if (!line || !refRe.test(line)) continue;
    const parts = line.split(/(?<=[。！？!?])\s*/);
    for (const seg of parts) {
      if (refRe.test(seg)) {
        const cleaned = cleanClaimMarkdown(seg);
        if (cleaned.length >= 4) {
          return cleaned.length > maxChars
            ? `${cleaned.slice(0, maxChars - 1).trimEnd()}…`
            : cleaned;
        }
      }
    }
  }

  // Fallback: check qa-flow / qa-chart blocks referencing this footnote
  FENCED_BLOCK_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = FENCED_BLOCK_RE.exec(text)) !== null) {
    const lang = (match[1] || '').trim().toLowerCase();
    if (lang !== 'qa-flow' && lang !== 'qa-chart') continue;
    try {
      const obj = JSON.parse(match[2]) as Record<string, unknown>;
      if (lang === 'qa-flow') {
        const steps = Array.isArray(obj.steps) ? obj.steps : [];
        for (const st of steps) {
          if (
            st &&
            typeof st === 'object' &&
            Array.isArray((st as { cite_refs?: unknown[] }).cite_refs) &&
            (st as { cite_refs: unknown[] }).cite_refs.includes(refNum)
          ) {
            const title = String((st as { title?: unknown }).title ?? '').trim();
            const summary = String((st as { summary?: unknown }).summary ?? '').trim();
            const combined = title && summary ? `${title}：${summary}` : title || summary;
            if (combined) {
              return combined.length > maxChars
                ? `${combined.slice(0, maxChars - 1).trimEnd()}…`
                : combined;
            }
          }
        }
        const kpis = Array.isArray(obj.kpis) ? obj.kpis : [];
        for (const kpi of kpis) {
          if (
            kpi &&
            typeof kpi === 'object' &&
            (kpi as { cite_ref?: unknown }).cite_ref === refNum
          ) {
            const lbl = String((kpi as { label?: unknown }).label ?? '').trim();
            const val = String((kpi as { value?: unknown }).value ?? '').trim();
            if (lbl || val) return `${lbl}：${val}`.replace(/^：|：$/g, '');
          }
        }
      } else if (
        lang === 'qa-chart' &&
        Array.isArray(obj.cite_refs) &&
        obj.cite_refs.includes(refNum)
      ) {
        const title = String(obj.title ?? '').trim();
        if (title) {
          return title.length > maxChars
            ? `${title.slice(0, maxChars - 1).trimEnd()}…`
            : title;
        }
      }
    } catch {
      // Ignore partial/invalid JSON during streaming
    }
  }

  return '';
}
