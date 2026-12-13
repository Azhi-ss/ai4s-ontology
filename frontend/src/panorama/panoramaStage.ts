import { getPanoramaPalette } from '../styles/themeTokens';
import { mataiCore } from './mataiCoreModel';

export interface CoreNode {
  id: string;
  label: string;
  en: string;
  layer: string;
  module: string;
  x: number;
  y: number;
  w: number;
  h: number;
  def: string;
  ext: string;
  int: string;
  boundary: string;
  isPSSP?: boolean;
  isFirewall?: boolean;
}

export interface CoreEdge {
  id: string;
  code: string;
  label: string;
  source: string;
  target: string;
  kind: string;
  curve: number;
}

export interface CoreZone {
  id: string;
  module: string;
  dashed: boolean;
  x: number;
  y: number;
  w: number;
  h: number;
  title: string;
  sub: string;
}

export interface EvidenceCase {
  badge: string;
  title: string;
  summary: string;
  evidence: string;
  nodes: readonly string[];
  edges: readonly string[];
}

export type PanoramaTier = 'layered' | 'full';
export type LayerScope = 'full' | 'l0';
export type CaseId = 'none' | 'caseA' | 'caseB' | 'caseC';
export type ExpandableModuleId = 'M1' | 'M2' | 'M3' | 'M4' | 'M5' | 'L05';

export interface PanoramaUi {
  tier: PanoramaTier;
  scope: LayerScope;
  expandedModules: ReadonlySet<string>;
  showPssp: boolean;
  showCapability: boolean;
  showFirewall: boolean;
  caseId: CaseId;
}

interface LiveNode extends CoreNode {
  origX: number;
  origY: number;
}

const SOURCE_NODES = mataiCore.INITIAL_NODES as unknown as CoreNode[];
const SOURCE_EDGES = mataiCore.EDGES as unknown as CoreEdge[];
const SOURCE_ZONES = mataiCore.ZONES as unknown as CoreZone[];
const CASES = mataiCore.EVIDENCE_CASES as unknown as Record<Exclude<CaseId, 'none'>, EvidenceCase>;
const FIREWALL_EDGES = new Set<string>(mataiCore.FIREWALL_EDGE_IDS);
const WORLD_W = mataiCore.WORLD_W;
const WORLD_H = mataiCore.WORLD_H;

export const LAYERED_ZONE_SHORT_TITLE: Record<ExpandableModuleId, string> = {
  M1: 'M1 制备与工艺',
  M2: 'M2 多尺度结构',
  M3: 'M3 本征性质',
  M4: 'M4 服役性能',
  M5: 'M5 观测底座',
  L05: 'L0.5 工业插件',
};

export const MODULE_LABEL: Record<string, string> = {
  M1: 'M1 制备与工艺',
  M2: 'M2 多尺度结构',
  M3: 'M3 本征理化性质',
  M4: 'M4 服役性能与失效',
  M5: 'M5 观测与真实结果',
  L05: 'L0.5 工业研发中层',
  CAP: '正交 AI4S 能力层',
};

export function evidenceCase(id: Exclude<CaseId, 'none'>): EvidenceCase {
  return CASES[id];
}

export function findCoreNode(id: string): CoreNode | undefined {
  return SOURCE_NODES.find((node) => node.id === id);
}

export function findCoreZoneByModule(moduleId: string): CoreZone | undefined {
  return SOURCE_ZONES.find((zone) => zone.module === moduleId);
}

export function linkedNodes(
  id: string,
  ui: PanoramaUi,
): { id: string; label: string; code: string }[] {
  if (ui.tier === 'layered') return [];
  const seen = new Set<string>();
  const links: { id: string; label: string; code: string }[] = [];
  for (const edge of SOURCE_EDGES) {
    if (edge.kind === 'pssp' && !ui.showPssp) continue;
    if (edge.kind === 'cap' && !ui.showCapability) continue;
    const otherId = edge.source === id ? edge.target : edge.target === id ? edge.source : null;
    if (!otherId) continue;
    const other = findCoreNode(otherId);
    if (!other) continue;
    if (other.module === 'CAP' && !ui.showCapability) continue;
    if (other.layer === 'L0.5' && ui.scope !== 'full') continue;
    const key = `${other.id}:${edge.code}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const outbound = edge.source === id;
    links.push({
      id: other.id,
      label: other.label,
      code: outbound ? edge.code : `← ${edge.code}`,
    });
  }
  return links;
}

export function visibleClassCount(scope: LayerScope): number {
  return SOURCE_NODES.filter((node) => {
    if (node.module === 'CAP') return false;
    if (scope === 'l0' && node.layer === 'L0.5') return false;
    return true;
  }).length;
}

export function visibleRelationCount(scope: LayerScope): number {
  const codes = new Set<string>();
  for (const edge of SOURCE_EDGES) {
    if (edge.kind === 'pssp' || edge.kind === 'cap') continue;
    if (scope === 'l0' && edge.kind === 'l05') continue;
    codes.add(edge.code);
  }
  return codes.size;
}

function zoneVisible(zone: CoreZone, ui: PanoramaUi): boolean {
  if (zone.module === 'CAP') {
    return ui.tier === 'full' && ui.showCapability;
  }
  if (zone.module === 'L05') {
    return ui.scope === 'full';
  }
  return true;
}

function nodeVisible(node: LiveNode, ui: PanoramaUi): boolean {
  if (ui.tier === 'layered') {
    if (node.module === 'CAP') return false;
    if (node.layer === 'L0.5' && ui.scope !== 'full') return false;
    return ui.expandedModules.has(node.module);
  }
  if (node.module === 'CAP') return ui.showCapability;
  if (node.layer === 'L0.5') return ui.scope === 'full';
  return true;
}

function edgeVisible(edge: CoreEdge, nodes: Map<string, LiveNode>, ui: PanoramaUi): boolean {
  if (ui.tier === 'layered') return false;
  if (edge.kind === 'pssp' && !ui.showPssp) return false;
  if (edge.kind === 'cap' && !ui.showCapability) return false;
  const source = nodes.get(edge.source);
  const target = nodes.get(edge.target);
  return Boolean(source && target && nodeVisible(source, ui) && nodeVisible(target, ui));
}

function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + w, y, x + w, y + h, radius);
  ctx.arcTo(x + w, y + h, x, y + h, radius);
  ctx.arcTo(x, y + h, x, y, radius);
  ctx.arcTo(x, y, x + w, y, radius);
  ctx.closePath();
}

function borderPoint(node: LiveNode, targetX: number, targetY: number, pad = 4) {
  const dx = targetX - node.x;
  const dy = targetY - node.y;
  if (Math.abs(dx) < 0.001 && Math.abs(dy) < 0.001) return { x: node.x, y: node.y };
  const hw = node.w / 2 + pad;
  const hh = node.h / 2 + pad;
  const sx = Math.abs(dx) > 0.001 ? hw / Math.abs(dx) : Infinity;
  const sy = Math.abs(dy) > 0.001 ? hh / Math.abs(dy) : Infinity;
  const t = Math.min(sx, sy);
  return { x: node.x + dx * t, y: node.y + dy * t };
}

function arrowHead(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  angle: number,
  size: number,
  color: string,
) {
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x - size * Math.cos(angle - 0.45), y - size * Math.sin(angle - 0.45));
  ctx.lineTo(x - size * Math.cos(angle + 0.45), y - size * Math.sin(angle + 0.45));
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
}

function hitTestNode(nodes: LiveNode[], ui: PanoramaUi, wx: number, wy: number): LiveNode | null {
  for (let i = nodes.length - 1; i >= 0; i -= 1) {
    const node = nodes[i];
    if (!nodeVisible(node, ui)) continue;
    if (
      wx >= node.x - node.w / 2 &&
      wx <= node.x + node.w / 2 &&
      wy >= node.y - node.h / 2 &&
      wy <= node.y + node.h / 2
    ) {
      return node;
    }
  }
  return null;
}

function hitTestZone(zones: CoreZone[], ui: PanoramaUi, wx: number, wy: number): CoreZone | null {
  for (let i = zones.length - 1; i >= 0; i -= 1) {
    const zone = zones[i];
    if (!zoneVisible(zone, ui)) continue;
    if (
      wx >= zone.x &&
      wx <= zone.x + zone.w &&
      wy >= zone.y &&
      wy <= zone.y + zone.h
    ) {
      return zone;
    }
  }
  return null;
}

export interface StageSnapshot {
  zoomText: string;
  selectedId: string | null;
}

export interface StageCallbacks {
  onChange: (snapshot: StageSnapshot) => void;
  onToggleLayer?: (moduleId: ExpandableModuleId) => void;
}

export class PanoramaStage {
  private readonly canvas: HTMLCanvasElement;
  private readonly host: HTMLElement;
  private readonly ctx: CanvasRenderingContext2D;
  private readonly nodes: LiveNode[];
  private readonly nodeMap: Map<string, LiveNode>;
  private readonly onChange: (snapshot: StageSnapshot) => void;
  private readonly onToggleLayer?: (moduleId: ExpandableModuleId) => void;
  private ui: PanoramaUi = {
    tier: 'layered',
    scope: 'full',
    expandedModules: new Set<string>(),
    showPssp: true,
    showCapability: true,
    showFirewall: false,
    caseId: 'none',
  };
  private camera = { x: 24, y: 24, scale: 0.6 };
  private viewW = 800;
  private viewH = 600;
  private dpr = 1;
  private hovered: LiveNode | null = null;
  private hoveredZone: CoreZone | null = null;
  private selected: LiveNode | null = null;
  private dragging: LiveNode | null = null;
  private panning = false;
  private dragOffset = { x: 0, y: 0 };
  private panStart = { x: 0, y: 0 };
  private pointerDown = { x: 0, y: 0 };
  private frame = 0;
  private alive = true;
  private readonly observer: ResizeObserver;

  constructor(
    canvas: HTMLCanvasElement,
    host: HTMLElement,
    callbacks: StageCallbacks,
  ) {
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('无法创建全景画布');
    this.canvas = canvas;
    this.host = host;
    this.ctx = ctx;
    this.onChange = callbacks.onChange;
    this.onToggleLayer = callbacks.onToggleLayer;
    this.nodes = SOURCE_NODES.map((node) => ({ ...node, origX: node.x, origY: node.y }));
    this.nodeMap = new Map(this.nodes.map((node) => [node.id, node]));
    this.resize();
    this.fit();
    this.emit();
    this.frame = requestAnimationFrame(() => this.render());
    this.observer = new ResizeObserver(() => {
      const prevW = this.viewW;
      const prevH = this.viewH;
      this.resize();
      if (this.viewW !== prevW || this.viewH !== prevH) {
        this.fit();
      }
    });
    this.observer.observe(host);
    canvas.addEventListener('pointerdown', this.onPointerDown);
    window.addEventListener('pointermove', this.onPointerMove);
    window.addEventListener('pointerup', this.onPointerUp);
    canvas.addEventListener('wheel', this.onWheel, { passive: false });
  }

  setUi(ui: PanoramaUi) {
    const tierChanged = ui.tier !== this.ui.tier;
    const fullFramingChanged =
      ui.tier === 'full' &&
      (ui.caseId !== this.ui.caseId ||
        ui.scope !== this.ui.scope ||
        ui.showCapability !== this.ui.showCapability);
    this.ui = ui;

    if (tierChanged) {
      this.resetNodePositions();
      this.hovered = null;
      this.hoveredZone = null;
      this.dragging = null;
      this.panning = false;
    }

    if (this.selected && !nodeVisible(this.selected, ui)) {
      this.selected = null;
      this.emit();
    }

    // Critical invariant: in `layered` tier, expanding/collapsing layers or toggling `仅 Pure L0`
    // MUST NEVER trigger zoom, pan, or positional drift.
    if (tierChanged || fullFramingChanged) {
      this.fit();
    }
  }

  select(id: string | null) {
    const candidate = id ? this.nodeMap.get(id) ?? null : null;
    this.selected = candidate && nodeVisible(candidate, this.ui) ? candidate : null;
    this.emit();
  }

  zoomBy(factor: number) {
    if (this.ui.tier === 'layered') return;
    const cx = this.viewW * 0.5;
    const cy = this.viewH * 0.5;
    const next = Math.min(2.2, Math.max(0.28, this.camera.scale * factor));
    const ratio = next / this.camera.scale;
    this.camera.x = cx - (cx - this.camera.x) * ratio;
    this.camera.y = cy - (cy - this.camera.y) * ratio;
    this.camera.scale = next;
    this.syncCameraDataset();
    this.emit();
  }

  reset() {
    this.resetNodePositions();
    this.fit();
  }

  destroy() {
    this.alive = false;
    cancelAnimationFrame(this.frame);
    this.observer.disconnect();
    this.canvas.removeEventListener('pointerdown', this.onPointerDown);
    window.removeEventListener('pointermove', this.onPointerMove);
    window.removeEventListener('pointerup', this.onPointerUp);
    this.canvas.removeEventListener('wheel', this.onWheel);
  }

  private resetNodePositions() {
    this.nodes.forEach((node) => {
      node.x = node.origX;
      node.y = node.origY;
    });
  }

  private emit() {
    this.onChange({
      zoomText: `${Math.round(this.camera.scale * 100)}%`,
      selectedId: this.selected?.id ?? null,
    });
  }

  private resize() {
    const rect = this.host.getBoundingClientRect();
    this.viewW = Math.max(320, Math.round(rect.width));
    this.viewH = Math.max(240, Math.round(rect.height));
    this.dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.floor(this.viewW * this.dpr);
    this.canvas.height = Math.floor(this.viewH * this.dpr);
  }

  private syncCameraDataset() {
    this.canvas.dataset.camera = `${this.camera.x.toFixed(3)},${this.camera.y.toFixed(3)},${this.camera.scale.toFixed(5)}`;
  }

  private fit() {
    // In `layered` tier, always frame the fixed 6-layer map box (y: 146..1096) so all 6 blocks
    // stay at invariant screen coordinates across layer clicks and `仅 Pure L0` toggles.
    const topY =
      this.ui.tier === 'layered'
        ? 146
        : this.ui.showCapability
          ? 16
          : 150;
    const bottomY =
      this.ui.tier === 'layered'
        ? 1096
        : this.ui.scope === 'full'
          ? 1094
          : 872;
    const contentH = bottomY - topY;
    const pad = 28;
    const availW = Math.max(280, this.viewW - pad * 2);
    const availH = Math.max(180, this.viewH - pad * 2);
    const scale = Math.min(availW / WORLD_W, availH / contentH, 1.05);
    this.camera.scale = Math.max(0.18, scale);
    this.camera.x = (this.viewW - WORLD_W * this.camera.scale) * 0.5;
    this.camera.y = pad + (availH - contentH * this.camera.scale) * 0.5 - topY * this.camera.scale;
    this.syncCameraDataset();
    this.emit();
  }

  private screenToWorld(sx: number, sy: number) {
    return {
      x: (sx - this.camera.x) / this.camera.scale,
      y: (sy - this.camera.y) / this.camera.scale,
    };
  }

  private localPoint(event: PointerEvent | MouseEvent) {
    const rect = this.canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  private onPointerDown = (event: PointerEvent) => {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    const point = this.localPoint(event);
    this.pointerDown = point;
    if (this.ui.tier === 'layered') {
      // No node dragging or stage panning in `layered` tier
      return;
    }
    const world = this.screenToWorld(point.x, point.y);
    const hit = hitTestNode(this.nodes, this.ui, world.x, world.y);
    if (hit) {
      this.dragging = hit;
      this.dragOffset = { x: world.x - hit.x, y: world.y - hit.y };
    } else {
      this.panning = true;
      this.panStart = { x: point.x - this.camera.x, y: point.y - this.camera.y };
    }
  };

  private onPointerMove = (event: PointerEvent) => {
    const point = this.localPoint(event);
    const world = this.screenToWorld(point.x, point.y);

    if (this.ui.tier === 'layered') {
      const hitNode = hitTestNode(this.nodes, this.ui, world.x, world.y);
      const hitZone = hitNode ? null : hitTestZone(SOURCE_ZONES, this.ui, world.x, world.y);
      this.hovered = hitNode;
      this.hoveredZone = hitZone;
      this.canvas.style.cursor = hitNode || hitZone ? 'pointer' : 'default';
      return;
    }

    if (this.dragging) {
      this.dragging.x = world.x - this.dragOffset.x;
      this.dragging.y = world.y - this.dragOffset.y;
      return;
    }
    if (this.panning) {
      this.camera.x = point.x - this.panStart.x;
      this.camera.y = point.y - this.panStart.y;
      return;
    }
    const hit = hitTestNode(this.nodes, this.ui, world.x, world.y);
    this.hovered = hit;
    this.hoveredZone = null;
    this.canvas.style.cursor = hit ? 'pointer' : 'grab';
  };

  private onPointerUp = (event: PointerEvent) => {
    const point = this.localPoint(event);
    const isClick = Math.hypot(point.x - this.pointerDown.x, point.y - this.pointerDown.y) < 6;
    this.dragging = null;
    this.panning = false;

    if (!isClick) return;
    const rect = this.canvas.getBoundingClientRect();
    if (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    ) {
      return;
    }

    const world = this.screenToWorld(point.x, point.y);
    const hitNode = hitTestNode(this.nodes, this.ui, world.x, world.y);

    if (this.ui.tier === 'layered') {
      if (hitNode) {
        this.selected = hitNode;
        this.emit();
        return;
      }
      const hitZone = hitTestZone(SOURCE_ZONES, this.ui, world.x, world.y);
      if (hitZone && hitZone.module in LAYERED_ZONE_SHORT_TITLE) {
        this.onToggleLayer?.(hitZone.module as ExpandableModuleId);
      }
      return;
    }

    // `full` tier: clicking layer headers/blank area NEVER collapses any layer
    this.selected = hitNode;
    this.emit();
  };

  private onWheel = (event: WheelEvent) => {
    if (this.ui.tier === 'layered') {
      // Strictly forbid zoom/pan in `layered` tier
      return;
    }
    event.preventDefault();
    const point = this.localPoint(event);
    const factor = event.deltaY < 0 ? 1.09 : 0.92;
    const next = Math.min(2.2, Math.max(0.28, this.camera.scale * factor));
    const ratio = next / this.camera.scale;
    this.camera.x = point.x - (point.x - this.camera.x) * ratio;
    this.camera.y = point.y - (point.y - this.camera.y) * ratio;
    this.camera.scale = next;
    this.emit();
  };

  private render = () => {
    if (!this.alive) return;
    const pal = getPanoramaPalette();
    const ctx = this.ctx;
    const ui = this.ui;
    const isLayered = ui.tier === 'layered';

    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, this.viewW, this.viewH);
    ctx.fillStyle = pal.stage;
    ctx.fillRect(0, 0, this.viewW, this.viewH);

    ctx.save();
    ctx.translate(this.camera.x, this.camera.y);
    ctx.scale(this.camera.scale, this.camera.scale);

    const visibleZoneModules: string[] = [];
    for (const zone of SOURCE_ZONES) {
      if (!zoneVisible(zone, ui)) continue;
      visibleZoneModules.push(zone.module);
      const isZoneHovered = isLayered && this.hoveredZone?.id === zone.id;
      const isZoneExpanded = isLayered && ui.expandedModules.has(zone.module);

      roundRect(ctx, zone.x, zone.y, zone.w, zone.h, 12);
      ctx.fillStyle = pal.zone;
      ctx.fill();
      ctx.setLineDash(zone.dashed ? [5, 4] : []);
      ctx.lineWidth = isZoneHovered || isZoneExpanded ? 1.6 : 1;
      ctx.strokeStyle = isZoneHovered
        ? pal.accent
        : isZoneExpanded
          ? pal.copperInk
          : zone.dashed
            ? pal.sage
            : pal.divider;
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.save();
      if (isLayered) {
        // Layered tier: render ONLY the concise short title
        const shortTitle =
          LAYERED_ZONE_SHORT_TITLE[zone.module as ExpandableModuleId] ?? zone.title;
        ctx.beginPath();
        ctx.rect(zone.x + 16, zone.y + 12, zone.w - 32, 30);
        ctx.clip();
        ctx.font = '600 16px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.fillStyle = pal.copperInk;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(shortTitle, zone.x + 18, zone.y + 15);
      } else {
        ctx.beginPath();
        ctx.rect(zone.x + 14, zone.y + 10, zone.w - 28, 34);
        ctx.clip();
        ctx.font = '600 12px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.fillStyle = pal.copperInk;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(zone.title, zone.x + 14, zone.y + 10);
        ctx.font = '400 11px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.fillStyle = pal.secondary;
        ctx.fillText(zone.sub, zone.x + 14, zone.y + 28);
      }
      ctx.restore();
    }

    if (!isLayered) {
      ctx.fillStyle = pal.dot;
      for (let gx = 0; gx <= WORLD_W; gx += 22) {
        for (let gy = 0; gy <= WORLD_H; gy += 22) {
          ctx.beginPath();
          ctx.arc(gx, gy, 0.65, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      const lineY = 550;
      ctx.beginPath();
      ctx.moveTo(48, lineY);
      ctx.lineTo(WORLD_W - 48, lineY);
      ctx.setLineDash([6, 5]);
      ctx.lineWidth = 1;
      ctx.strokeStyle = ui.showFirewall ? pal.firewall : pal.inherited;
      ctx.stroke();
      ctx.setLineDash([]);
      const lineLabel = '本体论与认识论隔离';
      ctx.font = '500 11px "PingFang SC", "Microsoft YaHei", sans-serif';
      const labelWidth = ctx.measureText(lineLabel).width + 16;
      roundRect(ctx, WORLD_W / 2 - labelWidth / 2, lineY - 10, labelWidth, 20, 9);
      ctx.fillStyle = pal.stage;
      ctx.fill();
      ctx.lineWidth = 1;
      ctx.strokeStyle = ui.showFirewall ? pal.firewall : pal.divider;
      ctx.stroke();
      ctx.fillStyle = ui.showFirewall ? pal.firewall : pal.copperInk;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(lineLabel, WORLD_W / 2, lineY);
    }

    const caseConf = !isLayered && ui.caseId !== 'none' ? CASES[ui.caseId] : null;
    const caseNodes = caseConf ? new Set(caseConf.nodes) : null;
    const caseEdges = caseConf ? new Set(caseConf.edges) : null;
    const focus = this.hovered ?? this.selected;

    if (!isLayered) {
      const edges = [...SOURCE_EDGES].sort((a, b) => {
        const order: Record<string, number> = {
          l05: 0,
          core: 1,
          firewall_strong: 2,
          firewall_weak: 2,
          cap: 3,
          pssp: 4,
        };
        return (order[a.kind] ?? 1) - (order[b.kind] ?? 1);
      });

      for (const edge of edges) {
        if (!edgeVisible(edge, this.nodeMap, ui)) continue;
        const source = this.nodeMap.get(edge.source);
        const target = this.nodeMap.get(edge.target);
        if (!source || !target) continue;
        const linked =
          focus !== null && (edge.source === focus.id || edge.target === focus.id);
        const inCase = caseEdges?.has(edge.id) ?? false;
        const firewallOn = ui.showFirewall && FIREWALL_EDGES.has(edge.id);
        let dimmed = false;
        if (focus) dimmed = !linked;
        else if (caseEdges) dimmed = !inCase && edge.kind !== 'pssp';
        else if (ui.showFirewall) dimmed = !firewallOn && edge.kind !== 'pssp';

        const mx = (source.x + target.x) * 0.5;
        const my = (source.y + target.y) * 0.5;
        const dx = target.x - source.x;
        const dy = target.y - source.y;
        const dist = Math.hypot(dx, dy) || 1;
        const curve = edge.curve || 0;
        const cx = mx - (dy / dist) * curve;
        const cy = my + (dx / dist) * curve;
        const start = borderPoint(source, cx, cy, 2);
        const end = borderPoint(target, cx, cy, 6);

        ctx.save();
        if (dimmed) ctx.globalAlpha = 0.16;
        let color = pal.explicit;
        let width = 1.35;
        let dashed = false;
        if (edge.kind === 'pssp') {
          color = pal.highlight;
          width = 2.2;
        } else if (edge.kind === 'cap' || edge.kind === 'l05') {
          color = pal.inherited;
          dashed = true;
        } else if (edge.kind === 'firewall_weak') {
          color = pal.firewall;
          dashed = true;
        } else if (edge.kind === 'firewall_strong') {
          color = pal.firewall;
        }
        if (inCase) {
          color = pal.accent;
          width = 2.1;
        }
        if (linked) {
          color = pal.ink;
          width = 2.1;
        }
        if (dashed) ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(start.x, start.y);
        ctx.quadraticCurveTo(cx, cy, end.x, end.y);
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.stroke();
        ctx.setLineDash([]);
        const angle = Math.atan2(end.y - cy, end.x - cx);
        arrowHead(ctx, end.x, end.y, angle, edge.kind === 'pssp' ? 8 : 6.5, color);

        const showLabel =
          edge.kind === 'pssp' || linked || inCase || (ui.showFirewall && firewallOn);
        if (showLabel && !dimmed) {
          const lx = 0.25 * start.x + 0.5 * cx + 0.25 * end.x;
          const ly = 0.25 * start.y + 0.5 * cy + 0.25 * end.y;
          const text = edge.label.split(' · ').pop() ?? edge.label;
          ctx.font = '500 10px "PingFang SC", "Microsoft YaHei", sans-serif';
          const tw = ctx.measureText(text).width + 10;
          roundRect(ctx, lx - tw / 2, ly - 8, tw, 16, 5);
          ctx.fillStyle = pal.card;
          ctx.fill();
          ctx.lineWidth = 1;
          ctx.strokeStyle = pal.divider;
          ctx.stroke();
          ctx.fillStyle = pal.copperInk;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(text, lx, ly);
        }
        ctx.restore();
      }
    }

    let visibleNodeCount = 0;
    for (const node of this.nodes) {
      if (!nodeVisible(node, ui)) continue;
      visibleNodeCount += 1;
      const left = node.x - node.w / 2;
      const top = node.y - node.h / 2;
      const inCase = caseNodes?.has(node.id) ?? false;
      const dimmed = caseNodes ? !inCase : false;
      ctx.save();
      if (dimmed) ctx.globalAlpha = 0.34;
      roundRect(ctx, left, top, node.w, node.h, 12);
      ctx.fillStyle = pal.card;
      ctx.fill();
      const selected = this.selected?.id === node.id;
      const hovered = this.hovered?.id === node.id;
      ctx.lineWidth = selected ? 2 : hovered ? 1.5 : 1;
      if (selected) ctx.strokeStyle = pal.selected;
      else if (hovered) ctx.strokeStyle = pal.accent;
      else if (!isLayered && ui.showPssp && node.isPSSP) ctx.strokeStyle = pal.highlight;
      else if (!isLayered && ui.showFirewall && node.isFirewall) ctx.strokeStyle = pal.firewall;
      else if (!isLayered && inCase) ctx.strokeStyle = pal.accent;
      else ctx.strokeStyle = pal.sage;
      ctx.stroke();

      if (node.module === 'CAP') {
        roundRect(ctx, left + 8, node.y - 4, 8, 8, 2);
        ctx.fillStyle = pal.attribute;
        ctx.fill();
      } else {
        ctx.beginPath();
        ctx.arc(left + 12, node.y, 4, 0, Math.PI * 2);
        ctx.fillStyle = pal.entity;
        ctx.fill();
      }

      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = pal.ink;
      const textX = node.x + (node.module === 'CAP' ? 4 : 6);
      if (isLayered || node.h < 50) {
        // Layered tier renders concise Chinese class-name cards only
        ctx.font = isLayered
          ? '600 13px "PingFang SC", "Microsoft YaHei", sans-serif'
          : '600 12px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.fillText(node.label, textX, node.y, node.w - 28);
      } else {
        ctx.font = '600 12px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.fillText(node.label, textX, node.y - 8, node.w - 28);
        ctx.font = '400 10px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.fillStyle = pal.secondary;
        ctx.fillText(node.en, textX, node.y + 9, node.w - 28);
      }
      ctx.restore();
    }

    ctx.restore();
    this.canvas.dataset.ready = '1';
    this.canvas.dataset.tier = ui.tier;
    this.canvas.dataset.camera = `${this.camera.x.toFixed(3)},${this.camera.y.toFixed(3)},${this.camera.scale.toFixed(5)}`;
    this.canvas.dataset.visibleZones = visibleZoneModules.join(',');
    this.canvas.dataset.expandedZones = Array.from(ui.expandedModules).sort().join(',');
    this.canvas.dataset.visibleNodeCount = String(visibleNodeCount);
    this.frame = requestAnimationFrame(this.render);
  };
}
