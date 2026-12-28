/**
 * Read computed CSS variables from :root so ECharts / G6 configurations consume
 * the unified Scholarly Atlas design tokens without hardcoded hex colors in TSX.
 */
export interface AtlasChartPalette {
  bgCanvas: string;
  bgPanel: string;
  line: string;
  textPrimary: string;
  textSecondary: string;
  accent: string;
  graphEntity: string;
  graphRelation: string;
  graphAttribute: string;
  graphParameter: string;
  graphDeprecated: string;
  graphEdge: string;
  diffAdd: string;
  diffAddBg: string;
  diffModify: string;
  diffModifyBg: string;
  diffDelete: string;
  diffDeleteBg: string;
  fontSans: string;
}

function readVar(styles: CSSStyleDeclaration | null, name: string): string {
  return styles ? styles.getPropertyValue(name).trim() : '';
}

export function getAtlasChartPalette(): AtlasChartPalette {
  const styles =
    typeof window !== 'undefined' && typeof document !== 'undefined'
      ? window.getComputedStyle(document.documentElement)
      : null;

  return {
    bgCanvas: readVar(styles, '--bg-canvas'),
    bgPanel: readVar(styles, '--bg-panel'),
    line: readVar(styles, '--line'),
    textPrimary: readVar(styles, '--text-primary'),
    textSecondary: readVar(styles, '--text-secondary'),
    accent: readVar(styles, '--accent'),
    graphEntity: readVar(styles, '--graph-entity'),
    graphRelation: readVar(styles, '--graph-relation'),
    graphAttribute: readVar(styles, '--graph-attribute'),
    graphParameter: readVar(styles, '--graph-parameter'),
    graphDeprecated: readVar(styles, '--graph-deprecated'),
    graphEdge: readVar(styles, '--graph-edge'),
    diffAdd: readVar(styles, '--diff-add'),
    diffAddBg: readVar(styles, '--diff-add-bg'),
    diffModify: readVar(styles, '--diff-modify'),
    diffModifyBg: readVar(styles, '--diff-modify-bg'),
    diffDelete: readVar(styles, '--diff-delete'),
    diffDeleteBg: readVar(styles, '--diff-delete-bg'),
    fontSans: readVar(styles, '--font-sans'),
  };
}

export interface PanoramaPalette {
  ink: string;
  secondary: string;
  copperInk: string;
  stage: string;
  card: string;
  zone: string;
  divider: string;
  sage: string;
  entity: string;
  attribute: string;
  explicit: string;
  inherited: string;
  highlight: string;
  selected: string;
  accent: string;
  firewall: string;
  dot: string;
}

export function getPanoramaPalette(): PanoramaPalette {
  const styles =
    typeof window !== 'undefined' && typeof document !== 'undefined'
      ? window.getComputedStyle(document.documentElement)
      : null;

  return {
    ink: readVar(styles, '--pano-ink'),
    secondary: readVar(styles, '--pano-secondary'),
    copperInk: readVar(styles, '--pano-copper-ink'),
    stage: readVar(styles, '--pano-stage'),
    card: readVar(styles, '--pano-surface'),
    zone: readVar(styles, '--pano-zone'),
    divider: readVar(styles, '--pano-divider'),
    sage: readVar(styles, '--pano-sage'),
    entity: readVar(styles, '--pano-entity'),
    attribute: readVar(styles, '--pano-attribute'),
    explicit: readVar(styles, '--pano-explicit'),
    inherited: readVar(styles, '--pano-inherited'),
    highlight: readVar(styles, '--pano-copper'),
    selected: readVar(styles, '--pano-selected'),
    accent: readVar(styles, '--pano-accent'),
    firewall: readVar(styles, '--pano-firewall'),
    dot: readVar(styles, '--pano-dot'),
  };
}

export interface ScholarlyAtlasChartPalette {
  surface: string;
  divider: string;
  axisLine: string;
  subtleLine: string;
  ink: string;
  secondary: string;
  accent: string;
  copperInk: string;
  seriesColors: string[];
  seriesFills: string[];
  fontSans: string;
  fontNum: string;
}

export interface SpiralStagePalette {
  bgCanvas: string;
  bgPanel: string;
  bgRaised: string;
  line: string;
  lineStrong: string;
  ink: string;
  inkSoft: string;
  muted: string;
  onticCore: string;
  onticHub: string;
  onticLeaf: string;
  onticEdge: string;
  onticBorder: string;
  epistemicCore: string;
  epistemicHub: string;
  epistemicLeaf: string;
  epistemicEdge: string;
  epistemicBorder: string;
  selectedGold: string;
  crossArc: string;
  attribute: string;
  diffAdd: string;
  diffMod: string;
  diffDep: string;
  fontSans: string;
}

export function getSpiralStagePalette(): SpiralStagePalette {
  const styles =
    typeof window !== 'undefined' && typeof document !== 'undefined'
      ? window.getComputedStyle(document.documentElement)
      : null;

  const pick = (varName: string, fallbackVar?: string): string =>
    readVar(styles, varName) || (fallbackVar ? readVar(styles, fallbackVar) : '') || 'currentColor';

  return {
    bgCanvas: pick('--bg-canvas'),
    bgPanel: pick('--bg-panel'),
    bgRaised: pick('--bg-raised', '--bg-panel'),
    line: pick('--line'),
    lineStrong: pick('--line-strong', '--line'),
    ink: pick('--text-primary'),
    inkSoft: pick('--text-secondary'),
    muted: pick('--text-tertiary'),
    onticCore: pick('--accent'),
    onticHub: pick('--graph-entity'),
    onticLeaf: pick('--atlas-std-sosa-border', '--graph-entity'),
    onticEdge: pick('--graph-edge'),
    onticBorder: pick('--accent-border'),
    epistemicCore: pick('--copper-ink'),
    epistemicHub: pick('--copper'),
    epistemicLeaf: pick('--pano-relation', '--copper'),
    epistemicEdge: pick('--pano-relation', '--copper'),
    epistemicBorder: pick('--copper-border'),
    selectedGold: pick('--pano-selected', '--copper'),
    crossArc: pick('--pano-explicit', '--copper'),
    attribute: pick('--graph-attribute'),
    diffAdd: pick('--diff-add'),
    diffMod: pick('--diff-modify'),
    diffDep: pick('--diff-delete'),
    fontSans: pick('--font-sans'),
  };
}

export function getScholarlyAtlasChartPalette(): ScholarlyAtlasChartPalette {
  const styles =
    typeof window !== 'undefined' && typeof document !== 'undefined'
      ? window.getComputedStyle(document.documentElement)
      : null;

  return {
    surface: readVar(styles, '--sa-surface'),
    divider: readVar(styles, '--sa-divider'),
    axisLine: readVar(styles, '--sa-axis-line'),
    subtleLine: readVar(styles, '--sa-subtle-line'),
    ink: readVar(styles, '--sa-ink'),
    secondary: readVar(styles, '--sa-secondary'),
    accent: readVar(styles, '--sa-accent'),
    copperInk: readVar(styles, '--sa-copper-ink'),
    seriesColors: [
      readVar(styles, '--sa-series-celadon'),
      readVar(styles, '--sa-series-copper'),
      readVar(styles, '--sa-series-slate'),
      readVar(styles, '--sa-series-moss'),
    ],
    seriesFills: [
      readVar(styles, '--sa-series-celadon-fill'),
      readVar(styles, '--sa-series-copper-fill'),
      readVar(styles, '--sa-series-slate-fill'),
      readVar(styles, '--sa-series-moss-fill'),
    ],
    fontSans: readVar(styles, '--sa-sans'),
    fontNum: readVar(styles, '--sa-num'),
  };
}
