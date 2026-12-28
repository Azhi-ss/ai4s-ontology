import { useCallback, useEffect, useRef } from 'react';
import { Graph, type IElementEvent } from '@antv/g6';
import type { UnifiedTermItem } from '../../types/ontology';
import type { AtlasG6GraphResult } from '../atlasG6GraphBuilder';
import { renderAtlasTooltipHtml } from './atlasTooltipHtml';

interface UseAtlasG6ControllerParams {
  isG6Lens: boolean;
  g6Graph: AtlasG6GraphResult;
  fitTriggerKey: string;
  termByCode: ReadonlyMap<string, UnifiedTermItem>;
  onSelectCode: (code: string) => void;
  onClearSelection?: () => void;
  onToggleCollapse: (nodeId: string) => void;
  prevNodePositionsRef: React.MutableRefObject<Map<string, { x: number; y: number }>>;
  pendingExpandOriginsRef: React.MutableRefObject<Map<string, { x: number; y: number }>>;
  draggedPositionsRef: React.MutableRefObject<Map<string, { x: number; y: number }>>;
  onDraggedPositionsChanged: () => void;
}

export interface AtlasG6ControllerHandle {
  chartHostRef: React.RefObject<HTMLDivElement>;
  handleZoomIn: () => void;
  handleZoomOut: () => void;
}

export interface G6Bounds {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

/**
 * Collect drag followers strictly within the same partition and along structural edges
 * (`inherit` / `prop`), preventing cross-partition relation edges from pulling foreign
 * partition nodes out of their home cluster.
 */
export function collectSamePartitionDragFollowers(
  graphResult: AtlasG6GraphResult,
  nodeId: string,
): Array<{ id: string; weight: number }> {
  const anchorMeta = graphResult.nodeMetaById.get(nodeId);
  const anchorPartition = anchorMeta?.partitionId || anchorMeta?.module || '';
  if (!anchorPartition) return [];

  const followers: Array<{ id: string; weight: number }> = [];
  const seen = new Set<string>([nodeId]);

  for (const edge of graphResult.data.edges ?? []) {
    const edgeId = String(edge.id ?? '');
    const edgeMeta = edgeId ? graphResult.edgeMetaById.get(edgeId) : undefined;
    if (edgeMeta && edgeMeta.kind !== 'inherit' && edgeMeta.kind !== 'prop') {
      continue;
    }
    const s = String(edge.source);
    const t = String(edge.target);
    let neighborId: string | null = null;
    let weight = 0.45;
    if (s === nodeId && t !== nodeId) {
      neighborId = t;
      weight = 0.45;
    } else if (t === nodeId && s !== nodeId) {
      neighborId = s;
      weight = 0.18;
    }
    if (!neighborId || seen.has(neighborId)) continue;

    const neighborMeta = graphResult.nodeMetaById.get(neighborId);
    const neighborPartition = neighborMeta?.partitionId || neighborMeta?.module || '';
    if (!neighborPartition || neighborPartition !== anchorPartition) {
      continue;
    }

    seen.add(neighborId);
    followers.push({ id: neighborId, weight });
  }

  return followers;
}

/**
 * Compute exact visible bounding union directly from rendered G6 node positions & sizes
 * so view-fitting is 100% idempotent across normal mode, fullscreen, and single-partition filters.
 */
function computeVisibleGraphBounds(
  graph: Graph,
  fallback: G6Bounds,
): G6Bounds {
  const nodes = graph.getData().nodes ?? [];
  if (nodes.length === 0) return fallback;

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;

  for (const n of nodes) {
    const id = String(n.id ?? '');
    let x = Number(n.style?.x ?? 0);
    let y = Number(n.style?.y ?? 0);
    if (id) {
      try {
        const [px, py] = graph.getElementPosition(id);
        if (Number.isFinite(px) && Number.isFinite(py)) {
          x = px;
          y = py;
        }
      } catch {
        // fallback to style coordinates
      }
    }
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;

    const rawSize = n.style?.size;
    const r = (typeof rawSize === 'number' ? rawSize : 18) / 2;
    const hasLabel = Boolean(n.style?.labelText);
    const halfW = r + (hasLabel ? 52 : 16);
    const halfH = r + (hasLabel ? 26 : 16);

    if (x - halfW < minX) minX = x - halfW;
    if (x + halfW > maxX) maxX = x + halfW;
    if (y - halfH < minY) minY = y - halfH;
    if (y + halfH > maxY) maxY = y + halfH;
  }

  if (!Number.isFinite(minX)) return fallback;
  return { minX, maxX, minY, maxY };
}

export function useAtlasG6Controller({
  isG6Lens,
  g6Graph,
  fitTriggerKey,
  termByCode,
  onSelectCode,
  onClearSelection,
  onToggleCollapse,
  prevNodePositionsRef,
  pendingExpandOriginsRef,
  draggedPositionsRef,
  onDraggedPositionsChanged,
}: UseAtlasG6ControllerParams): AtlasG6ControllerHandle {
  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const g6Ref = useRef<Graph | null>(null);
  const drawChainRef = useRef<Promise<void>>(Promise.resolve());
  const lastAppliedFitKeyRef = useRef<string>('');
  const latestGraphRef = useRef<AtlasG6GraphResult | null>(g6Graph);
  const lastClickRef = useRef<{ id: string; time: number }>({ id: '', time: 0 });
  const focusedCoreIdRef = useRef<string | null>(null);

  latestGraphRef.current = g6Graph;

  const handleSelectRef = useRef(onSelectCode);
  handleSelectRef.current = onSelectCode;
  const handleClearRef = useRef(onClearSelection);
  handleClearRef.current = onClearSelection;
  const toggleCollapseRef = useRef(onToggleCollapse);
  toggleCollapseRef.current = onToggleCollapse;
  const termByCodeRef = useRef(termByCode);
  termByCodeRef.current = termByCode;
  const onDraggedRef = useRef(onDraggedPositionsChanged);
  onDraggedRef.current = onDraggedPositionsChanged;

  const fitGraphToBounds = useCallback(
    async (
      graph: Graph,
      bounds: G6Bounds,
      options?: { maxZoom?: number; useExplicitBounds?: boolean },
    ) => {
      if ((graph.getData().nodes?.length ?? 0) === 0) return;
      const [vw, vh] = graph.getSize();
      if (!Number.isFinite(vw) || !Number.isFinite(vh) || vw < 40 || vh < 40) return;

      const resolvedBounds = options?.useExplicitBounds
        ? bounds
        : computeVisibleGraphBounds(graph, bounds);

      const contentW = Math.max(180, resolvedBounds.maxX - resolvedBounds.minX);
      const contentH = Math.max(140, resolvedBounds.maxY - resolvedBounds.minY);
      const maxFitZoom = options?.maxZoom ?? 1.05;
      const padX = Math.min(22, Math.max(8, Math.floor(vw * 0.05)));
      const padY = Math.min(22, Math.max(8, Math.floor(vh * 0.05)));

      const availW = Math.max(24, vw - padX * 2);
      const availH = Math.max(24, vh - padY * 2);
      const rawZoom = Math.min(availW / contentW, availH / contentH);
      const safeRawZoom = Number.isFinite(rawZoom) && rawZoom > 0 ? rawZoom : 0.6;
      const targetZoom = Math.max(
        0.18,
        Math.min(maxFitZoom, Math.round(safeRawZoom * 1000) / 1000),
      );

      await graph.zoomTo(targetZoom, false);
      const centerX = (resolvedBounds.minX + resolvedBounds.maxX) / 2;
      const centerY = (resolvedBounds.minY + resolvedBounds.maxY) / 2;
      if (!Number.isFinite(centerX) || !Number.isFinite(centerY)) return;

      // Absolute camera placement first so any drifted or broken camera self-heals immediately
      const absTx = (vw / 2 - centerX) * targetZoom;
      const absTy = (vh / 2 - centerY) * targetZoom;
      if (Number.isFinite(absTx) && Number.isFinite(absTy)) {
        await graph.translateTo([absTx, absTy], false);
      }

      const [vpX, vpY] = graph.getViewportByCanvas([centerX, centerY]);
      if (Number.isFinite(vpX) && Number.isFinite(vpY)) {
        const dx = vw / 2 - vpX;
        const dy = vh / 2 - vpY;
        if (
          Number.isFinite(dx) &&
          Number.isFinite(dy) &&
          (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5)
        ) {
          await graph.translateBy([dx, dy], false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    if (!isG6Lens) return;
    const host = chartHostRef.current;
    if (!host) return;

    lastAppliedFitKeyRef.current = '';
    focusedCoreIdRef.current = null;

    const graph = new Graph({
      container: host,
      devicePixelRatio: typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1,
      animation: false,
      zoomRange: [0.18, 4.2],
      padding: [24, 24, 24, 24],
      node: {
        state: {
          active: {
            halo: true,
            haloLineWidth: 6,
            haloStrokeOpacity: 0.28,
          },
          inactive: {
            opacity: 0.18,
          },
        },
      },
      edge: {
        state: {
          active: {
            lineWidth: 2.2,
            strokeOpacity: 0.94,
          },
          inactive: {
            opacity: 0.08,
          },
        },
      },
      behaviors: [
        {
          key: 'zoom-canvas',
          type: 'zoom-canvas',
          sensitivity: 1.1,
        },
        {
          key: 'drag-element',
          type: 'drag-element',
          enable: (event: { targetType?: string }) => event.targetType === 'node',
        },
        {
          key: 'drag-canvas',
          type: 'drag-canvas',
          enable: (event: { targetType?: string }) => event.targetType === 'canvas',
        },
        {
          key: 'hover-activate',
          type: 'hover-activate',
          degree: 1,
          direction: 'both',
        },
      ],
      plugins: [
        {
          key: 'tooltip',
          type: 'tooltip',
          trigger: 'hover',
          offset: [12, 12],
          enable: (event: { targetType?: string; target?: { id?: string } }) => {
            if (event.targetType === 'node') return true;
            if (event.targetType === 'edge') {
              const id = String(event.target?.id ?? '');
              const meta = latestGraphRef.current?.edgeMetaById.get(id);
              return Boolean(meta?.label);
            }
            return false;
          },
          getContent: (
            _event: unknown,
            items: Array<{ id?: string }> | undefined,
          ) => {
            const firstId = String(items?.[0]?.id ?? '');
            return renderAtlasTooltipHtml(
              firstId,
              latestGraphRef.current,
              termByCodeRef.current,
            );
          },
        },
      ],
    });

    const hideTooltips = () => {
      try {
        const plugin = graph.getPluginInstance('tooltip') as
          | { hide?: () => void }
          | undefined;
        plugin?.hide?.();
      } catch {
        // ignore if plugin unavailable
      }
      host.querySelectorAll<HTMLElement>('.tooltip').forEach((el) => {
        el.style.visibility = 'hidden';
      });
    };

    const clearHoverStates = () => {
      hideTooltips();
      try {
        const data = graph.getData();
        const reset: Record<string, string[]> = {};
        let hasState = false;
        for (const n of data.nodes ?? []) {
          if (n.id && graph.getElementState(n.id).length > 0) {
            reset[n.id] = [];
            hasState = true;
          }
        }
        for (const e of data.edges ?? []) {
          if (e.id && graph.getElementState(e.id).length > 0) {
            reset[e.id] = [];
            hasState = true;
          }
        }
        if (hasState) {
          void graph.setElementState(reset, false);
        }
      } catch {
        // ignore after unmount
      }
    };

    let pointerDownPt: { x: number; y: number } | null = null;
    let pointerDragged = false;
    const onPointerDown = (e: PointerEvent) => {
      pointerDownPt = { x: e.clientX, y: e.clientY };
      pointerDragged = false;
    };
    const onPointerMove = (e: PointerEvent) => {
      if (!pointerDownPt) return;
      if (Math.hypot(e.clientX - pointerDownPt.x, e.clientY - pointerDownPt.y) > 5) {
        pointerDragged = true;
      }
    };
    host.addEventListener('pointerdown', onPointerDown, true);
    host.addEventListener('pointermove', onPointerMove, true);

    graph.on('canvas:click', () => {
      clearHoverStates();
      if (pointerDragged) {
        pointerDragged = false;
        pointerDownPt = null;
        return;
      }
      pointerDownPt = null;
      handleClearRef.current?.();
    });
    host.addEventListener('mouseleave', clearHoverStates);

    graph.on('node:click', (event: IElementEvent) => {
      hideTooltips();
      const nodeId = String(event?.target?.id ?? '');
      if (!nodeId) return;
      const cur = latestGraphRef.current;
      const meta = cur?.nodeMetaById.get(nodeId);
      const now = performance.now();
      const isRapidSecondClick =
        lastClickRef.current.id === nodeId && now - lastClickRef.current.time < 320;
      lastClickRef.current = { id: nodeId, time: now };

      if (meta?.isVirtualModule) {
        if (isRapidSecondClick) {
          focusedCoreIdRef.current = null;
          toggleCollapseRef.current(nodeId);
          return;
        }
        if (g6Ref.current === graph && cur) {
          const isAlreadyFocused = focusedCoreIdRef.current === nodeId;
          const clusterBounds = cur.clusterBoundsByNodeId?.get(nodeId);
          focusedCoreIdRef.current = isAlreadyFocused ? null : nodeId;
          drawChainRef.current = drawChainRef.current
            .then(async () => {
              if (g6Ref.current !== graph) return;
              if (!isAlreadyFocused && clusterBounds) {
                await fitGraphToBounds(graph, clusterBounds, {
                  maxZoom: 2.05,
                  useExplicitBounds: true,
                });
              } else {
                await fitGraphToBounds(graph, cur.masterBounds, {
                  maxZoom: 1.05,
                });
              }
            })
            .catch(() => undefined);
        }
        return;
      }

      if (isRapidSecondClick && cur?.mode === 'entity' && meta?.hasFoldableChildren) {
        toggleCollapseRef.current(nodeId);
        return;
      }

      handleSelectRef.current(nodeId);
    });

    graph.on('node:dblclick', (event: IElementEvent) => {
      hideTooltips();
      const nodeId = String(event?.target?.id ?? '');
      if (!nodeId) return;
      const cur = latestGraphRef.current;
      if (cur?.mode !== 'entity') return;
      const meta = cur.nodeMetaById.get(nodeId);
      if (meta && (meta.isVirtualModule || meta.hasFoldableChildren)) {
        focusedCoreIdRef.current = null;
        toggleCollapseRef.current(nodeId);
      }
    });

    let dragAnchor: {
      id: string;
      lastX: number;
      lastY: number;
      followers: Array<{ id: string; weight: number }>;
    } | null = null;

    graph.on('node:dragstart', (event: IElementEvent) => {
      hideTooltips();
      const nodeId = String(event?.target?.id ?? '');
      const cur = latestGraphRef.current;
      if (!nodeId || cur?.mode !== 'entity') {
        dragAnchor = null;
        return;
      }
      try {
        const [x, y] = graph.getElementPosition(nodeId);
        const followers = collectSamePartitionDragFollowers(cur, nodeId);
        dragAnchor = { id: nodeId, lastX: x, lastY: y, followers };
      } catch {
        dragAnchor = null;
      }
    });

    graph.on('node:drag', (event: IElementEvent) => {
      if (!dragAnchor) return;
      const nodeId = String(event?.target?.id ?? '');
      if (nodeId !== dragAnchor.id) return;
      try {
        const [nx, ny] = graph.getElementPosition(nodeId);
        const dx = nx - dragAnchor.lastX;
        const dy = ny - dragAnchor.lastY;
        dragAnchor.lastX = nx;
        dragAnchor.lastY = ny;
        if (Math.abs(dx) < 0.05 && Math.abs(dy) < 0.05) return;
        const deltaMap: Record<string, [number, number]> = {};
        for (const f of dragAnchor.followers) {
          deltaMap[f.id] = [dx * f.weight, dy * f.weight];
        }
        if (Object.keys(deltaMap).length > 0) {
          void graph.translateElementBy(deltaMap, false);
        }
      } catch {
        // ignore transient drag frame
      }
    });

    graph.on('node:dragend', (event: IElementEvent) => {
      const nodeId = String(event?.target?.id ?? '');
      const cur = latestGraphRef.current;
      if (!nodeId || cur?.mode !== 'entity') {
        dragAnchor = null;
        return;
      }
      try {
        const [x, y] = graph.getElementPosition(nodeId);
        if (Number.isFinite(x) && Number.isFinite(y)) {
          draggedPositionsRef.current.set(nodeId, { x, y });
        }
        if (dragAnchor && dragAnchor.id === nodeId) {
          for (const f of dragAnchor.followers) {
            const [fx, fy] = graph.getElementPosition(f.id);
            if (Number.isFinite(fx) && Number.isFinite(fy)) {
              draggedPositionsRef.current.set(f.id, { x: fx, y: fy });
            }
          }
        }
        onDraggedRef.current();
      } catch {
        // ignore
      }
      dragAnchor = null;
    });

    let lastSize = {
      w: Math.round(host.clientWidth),
      h: Math.round(host.clientHeight),
    };
    let resizeRaf1: number | null = null;
    let resizeRaf2: number | null = null;

    const cancelPendingResize = () => {
      if (resizeRaf1 !== null) {
        window.cancelAnimationFrame(resizeRaf1);
        resizeRaf1 = null;
      }
      if (resizeRaf2 !== null) {
        window.cancelAnimationFrame(resizeRaf2);
        resizeRaf2 = null;
      }
    };

    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect) return;
      const nextW = Math.round(rect.width);
      const nextH = Math.round(rect.height);
      if (nextW < 64 || nextH < 64) return;
      if (Math.abs(nextW - lastSize.w) < 2 && Math.abs(nextH - lastSize.h) < 2) {
        return;
      }
      cancelPendingResize();
      resizeRaf1 = window.requestAnimationFrame(() => {
        resizeRaf1 = null;
        resizeRaf2 = window.requestAnimationFrame(() => {
          resizeRaf2 = null;
          drawChainRef.current = drawChainRef.current
            .then(async () => {
              if (g6Ref.current !== graph) return;
              const liveW = Math.round(host.clientWidth);
              const liveH = Math.round(host.clientHeight);
              if (liveW < 64 || liveH < 64) return;
              lastSize = { w: liveW, h: liveH };
              const cur = latestGraphRef.current;
              if (!cur || !graph.rendered) return;
              hideTooltips();
              graph.setSize(liveW, liveH);
              await graph.draw();
              const focusedId = focusedCoreIdRef.current;
              const focusedBounds = focusedId
                ? cur.clusterBoundsByNodeId?.get(focusedId)
                : undefined;
              if (focusedBounds) {
                await fitGraphToBounds(graph, focusedBounds, {
                  maxZoom: 2.05,
                  useExplicitBounds: true,
                });
              } else {
                await fitGraphToBounds(graph, cur.masterBounds, {
                  maxZoom: 1.05,
                });
              }
            })
            .catch(() => {
              // guard against unmount mid-resize
            });
        });
      });
    });
    ro.observe(host);

    g6Ref.current = graph;

    return () => {
      cancelPendingResize();
      host.removeEventListener('pointerdown', onPointerDown, true);
      host.removeEventListener('pointermove', onPointerMove, true);
      host.removeEventListener('mouseleave', clearHoverStates);
      ro.disconnect();
      g6Ref.current = null;
      graph.destroy();
    };
  }, [draggedPositionsRef, fitGraphToBounds, isG6Lens]);

  useEffect(() => {
    if (!isG6Lens) return;
    const graph = g6Ref.current;
    if (!graph) return;

    const shouldAutoFit = lastAppliedFitKeyRef.current !== fitTriggerKey;
    if (shouldAutoFit) {
      focusedCoreIdRef.current = null;
    }
    const targetPosById = new Map<string, { x: number; y: number }>();
    const bloomTargets: Array<{ id: string; x: number; y: number }> = [];

    const drawNodes = (g6Graph.data.nodes ?? []).map((n) => {
      const id = String(n.id);
      const tx = Number(n.style?.x ?? 0);
      const ty = Number(n.style?.y ?? 0);
      targetPosById.set(id, { x: tx, y: ty });

      const origin = pendingExpandOriginsRef.current.get(id);
      if (
        !shouldAutoFit &&
        g6Graph.mode === 'entity' &&
        origin &&
        !prevNodePositionsRef.current.has(id)
      ) {
        bloomTargets.push({ id, x: tx, y: ty });
        const jitter = ((id.charCodeAt(0) % 7) - 3) * 1.4;
        return {
          ...n,
          style: {
            ...n.style,
            x: origin.x + jitter,
            y: origin.y + jitter,
          },
        };
      }
      return n;
    });

    pendingExpandOriginsRef.current.clear();

    drawChainRef.current = drawChainRef.current
      .then(async () => {
        if (g6Ref.current !== graph) return;
        const isFirstRender = !graph.rendered;

        // Clear stale hover tooltips whenever graph data re-renders
        try {
          const plugin = graph.getPluginInstance('tooltip') as
            | { hide?: () => void }
            | undefined;
          plugin?.hide?.();
        } catch {
          // ignore
        }

        const validNodeIds = new Set(drawNodes.map((n) => String(n.id)));
        const safeEdges = (g6Graph.data.edges ?? []).filter(
          (e) =>
            validNodeIds.has(String(e.source)) && validNodeIds.has(String(e.target)),
        );

        graph.setData({
          nodes: drawNodes,
          edges: safeEdges,
        });

        const hostEl = chartHostRef.current;
        if (isFirstRender) {
          if (hostEl) {
            const cw = Math.round(hostEl.clientWidth);
            const ch = Math.round(hostEl.clientHeight);
            if (cw >= 64 && ch >= 64) {
              graph.setSize(cw, ch);
            }
          }
          await graph.render();
        } else {
          if (hostEl) {
            const cw = Math.round(hostEl.clientWidth);
            const ch = Math.round(hostEl.clientHeight);
            const [curW, curH] = graph.getSize();
            if (
              cw >= 64 &&
              ch >= 64 &&
              (Math.abs(cw - curW) >= 2 || Math.abs(ch - curH) >= 2)
            ) {
              graph.setSize(cw, ch);
            }
          }
          await graph.draw();
        }

        if (shouldAutoFit) {
          lastAppliedFitKeyRef.current = fitTriggerKey;
          await fitGraphToBounds(graph, g6Graph.masterBounds, {
            maxZoom: 1.05,
          });
        } else if (bloomTargets.length > 0) {
          const durationMs = 230;
          const startPos = new Map<string, { x: number; y: number }>();
          for (const bt of bloomTargets) {
            try {
              const [sx, sy] = graph.getElementPosition(bt.id);
              startPos.set(bt.id, { x: sx, y: sy });
            } catch {
              startPos.set(bt.id, { x: bt.x, y: bt.y });
            }
          }
          const t0 = performance.now();
          await new Promise<void>((resolve) => {
            const tick = (now: number) => {
              if (g6Ref.current !== graph) {
                resolve();
                return;
              }
              const raw = Math.min(1, (now - t0) / durationMs);
              const ease = 1 - Math.pow(1 - raw, 3);
              const posMap: Record<string, [number, number]> = {};
              for (const bt of bloomTargets) {
                const sp = startPos.get(bt.id) ?? bt;
                posMap[bt.id] = [
                  sp.x + (bt.x - sp.x) * ease,
                  sp.y + (bt.y - sp.y) * ease,
                ];
              }
              void graph.translateElementTo(posMap, false);
              if (raw < 1) {
                requestAnimationFrame(tick);
              } else {
                resolve();
              }
            };
            requestAnimationFrame(tick);
          });
        }

        prevNodePositionsRef.current = targetPosById;
      })
      .catch(() => {
        // guard against unmount mid-draw
      });
  }, [
    fitGraphToBounds,
    fitTriggerKey,
    g6Graph,
    isG6Lens,
    pendingExpandOriginsRef,
    prevNodePositionsRef,
  ]);

  const zoomByFactor = useCallback((factor: number) => {
    const graph = g6Ref.current;
    if (!graph) return;
    drawChainRef.current = drawChainRef.current
      .then(async () => {
        if (g6Ref.current !== graph) return;
        const rawCur = graph.getZoom();
        const cur = Number.isFinite(rawCur) && rawCur > 0 ? rawCur : 1;
        const next = Math.max(0.25, Math.min(3.2, Math.round(cur * factor * 100) / 100));
        await graph.zoomTo(next, false);
      })
      .catch(() => undefined);
  }, []);

  const handleZoomIn = useCallback(() => zoomByFactor(1.2), [zoomByFactor]);
  const handleZoomOut = useCallback(() => zoomByFactor(1 / 1.2), [zoomByFactor]);

  return { chartHostRef, handleZoomIn, handleZoomOut };
}
