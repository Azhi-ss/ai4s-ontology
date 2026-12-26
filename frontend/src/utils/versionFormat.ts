/**
 * Format an ontology version string for clean UI display by stripping SemVer
 * build-metadata suffixes (e.g. "1.0.0+import.15" -> "1.0.0").
 *
 * Underlying option values and API query parameters must always keep the raw
 * version string so backend lookups remain exact.
 */
export function formatDisplayVersion(raw?: string | null): string {
  const trimmed = (raw ?? '').trim();
  if (!trimmed) return '';
  const plusIdx = trimmed.indexOf('+');
  return plusIdx > 0 ? trimmed.slice(0, plusIdx) : trimmed;
}

export const formatOntologyVersion = formatDisplayVersion;

/**
 * Returns a hover tooltip preserving the full raw build string when build
 * metadata was stripped for display (e.g. "完整构建号：1.0.0+import.15").
 */
export function formatVersionTitle(
  raw?: string | null,
  fallback?: string,
): string | undefined {
  const trimmed = (raw ?? '').trim();
  if (!trimmed) return fallback;
  const display = formatDisplayVersion(trimmed);
  if (display !== trimmed) {
    return `完整构建号：${trimmed}`;
  }
  return fallback;
}
