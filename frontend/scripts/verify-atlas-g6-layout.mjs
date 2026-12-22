import assert from 'node:assert/strict';
import fs from 'node:fs';
import { build } from 'esbuild';

const outdir = '/tmp/g6-layout-selfcheck';
const bundled = await build({
  entryPoints: [
    './src/components/atlasG6GraphBuilder.ts',
    './src/components/atlasHierarchyFolding.ts',
  ],
  bundle: true,
  format: 'esm',
  write: false,
  outdir,
});

fs.mkdirSync(outdir, { recursive: true });
for (const f of bundled.outputFiles) {
  fs.writeFileSync(f.path, f.text);
}

const {
  buildYongxinOntologyIndex,
  layoutOrthogonalTreeCards,
  buildAtlasCapsuleGraph,
  buildAtlasCeladonEntityGraph,
  getPureInheritanceCeladonLayout,
} = await import(`${outdir}/atlasG6GraphBuilder.js`);
const {
  buildHierarchyForest,
  buildCollapsedSetForPreset,
  expandForestNodeOneLayer,
} = await import(`${outdir}/atlasHierarchyFolding.js`);

const apiBase = process.env.API_BASE || 'http://127.0.0.1:8765';

// Panes that reuse this layout, measured on the real page at a 1440x900 viewport: main atlas canvas
// 738x530, builder narrow column 385x320, release change-preview 1024x260. `fitZoom` mirrors
// useAtlasG6Controller.fitGraphToBounds (52px padding, clamped to 0.25..1.05). Which axis binds depends
// on the world ratio: height wins in the main pane up to worldW/worldH = 686/478 = 1.435, so a wide
// world (about worldW > 934 against a 651-high layout) starts losing zoom to its width instead; the two
// compact panes are height-bound at every size we have seen. The two compact heights are fixed by props.
// The floors are a readability budget, not a snapshot of today's numbers: a 22px entity circle must
// render at >= 13px (main), >= 8px (narrow) and >= 6px (preview) => zoom >= 0.59 / 0.36 / 0.27.
const REUSED_PANES = [
  { id: 'main', width: 738, height: 530, minZoom: 0.59 },
  { id: 'narrow', width: 385, height: 320, minZoom: 0.36 },
  { id: 'preview', width: 1024, height: 260, minZoom: 0.27 },
];
const fitZoom = (worldW, worldH, pane) =>
  Math.max(
    0.25,
    Math.min(1.05, Math.min((pane.width - 52) / worldW, (pane.height - 52) / worldH)),
  );

// Real bundles are the fixture, so a live backend is required: fail with the fix instead of a raw
// fetch error.
try {
  const probe = await fetch(`${apiBase}/api/v1/domains/alu/bundle`);
  assert.equal(probe.status, 200, `backend probe returned HTTP ${probe.status}`);
} catch (error) {
  console.error(
    `\nverify-atlas-g6-layout.mjs needs a live backend at ${apiBase}.\n` +
      `Start one with: make dev-backend   (or point API_BASE at an existing one)\n` +
      `Cause: ${error.message}\n`,
  );
  process.exit(1);
}

for (const domainId of ['alu', 'lfp', 'steel']) {
  const res = await fetch(`${apiBase}/api/v1/domains/${domainId}/bundle`);
  assert.equal(res.status, 200, `Failed fetching ${domainId} bundle`);
  const payload = await res.json();
  const bundle = payload.bundle ?? payload;

  const index = buildYongxinOntologyIndex(bundle, false);
  const activeEntities = index.entities;
  assert.ok(activeEntities.length > 50, `${domainId}: expected >50 active entities`);

  // 1. Lens 1 — Orthogonal Property-Card Tree: zero card AABB overlap
  const sampleRoot = index.roots[0] ?? activeEntities[0].code;
  const treeFocus = layoutOrthogonalTreeCards({
    index,
    rootCodes: [sampleRoot],
    allowedSet: null,
    collapsedSet: new Set(),
    showAttributes: true,
    includeInheritedAttributes: true,
  });
  assert.ok(treeFocus.cards.length >= 1, `${domainId}: focus tree must contain >=1 card`);
  for (let i = 0; i < treeFocus.cards.length; i += 1) {
    for (let j = i + 1; j < treeFocus.cards.length; j += 1) {
      const a = treeFocus.cards[i];
      const b = treeFocus.cards[j];
      const overlapX = a.x < b.x + b.width && a.x + a.width > b.x;
      const overlapY = a.y < b.y + b.height && a.y + a.height > b.y;
      assert.equal(
        overlapX && overlapY,
        false,
        `${domainId}: orthogonal cards overlap between ${a.code} and ${b.code}`,
      );
    }
  }

  // 2. Lens 2 — Entity Business Relations Capsule Graph: only allowed relations, states=[]
  const entWithRels =
    activeEntities.find(
      (e) => index.allowedRelationsForEntity(e.code).length > 0,
    ) ?? activeEntities[0];
  const capsuleGraph = buildAtlasCapsuleGraph({
    index,
    activeEntityCode: entWithRels.code,
    relFilter: 'all',
    diffOpByCode: new Map(),
  });
  assert.equal(capsuleGraph.mode, 'connections');
  assert.ok(
    capsuleGraph.entityNodeCount >= 1 &&
      capsuleGraph.entityNodeCount < activeEntities.length,
    `${domainId}: capsule view should isolate connected entities (${capsuleGraph.entityNodeCount})`,
  );
  for (const n of capsuleGraph.data.nodes) {
    assert.deepEqual(n.states, [], `${domainId}: capsule node states must be []`);
  }

  // 3. Lens 3 — Pure-Inheritance Celadon Cluster + L1/L2/全量 zero-drift folding
  const forest = buildHierarchyForest(
    activeEntities,
    bundle.domain_name || bundle.domain_id,
  );
  const master = getPureInheritanceCeladonLayout(activeEntities, forest);
  const spanW = master.bounds.maxX - master.bounds.minX;
  const spanH = master.bounds.maxY - master.bounds.minY;

  // Layout budget: the three reused panes still have to show readable circles after 适应画布. Derived
  // zoom is the exogenous invariant (the old `spanW <= 900 && spanH <= 680` cap was a hand-picked proxy
  // that could be widened without anyone noticing).
  const worldW = Math.max(240, spanW);
  const worldH = Math.max(180, spanH);
  const zoomText = REUSED_PANES.map((pane) => {
    const zoom = fitZoom(worldW, worldH, pane);
    assert.ok(
      zoom >= pane.minZoom,
      `${domainId}: ${pane.id} fit zoom ${zoom.toFixed(3)} is below the ${pane.minZoom} readability ` +
        `floor (world ${spanW.toFixed(0)}x${spanH.toFixed(0)})`,
    );
    return `${pane.id}=${zoom.toFixed(3)}`;
  }).join(' ');

  // The two distance rules the layout promises, both asserted from the exported coordinates (a pair the
  // layout kept exactly at a bound can measure up to `sqrt(0.1^2 + 0.1^2) = 0.14px` lower here, because
  // `posById` rounds to 0.1px; the shared tolerance below keeps only-quantisation cases from failing):
  //  - nodes of *different* L1 clusters keep `r_i + r_j + CROSS_CLUSTER_CLEARANCE` (asserted further down
  //    on the built graphs, from the rendered `style.size`);
  //  - nodes of the *same* cluster keep the layout's `minDist`, the density floor that makes the balls
  //    readable. Two entities across clusters already need 28px, so these two bounds imply the old,
  //    weaker ">= 18px between all entities".
  const CROSS_CLUSTER_CLEARANCE = 6;
  const MIN_INTRA_CLUSTER_DIST = 25;
  const COORD_ROUNDING_EPSILON = 0.15;

  // Group the nodes by L1 root and measure the plain centre distances for the report.
  const rootOf = new Map();
  for (const rootId of forest.rootIds) {
    const stack = [rootId];
    while (stack.length > 0) {
      const id = stack.pop();
      rootOf.set(id, rootId);
      for (const c of forest.nodesById.get(id)?.childIds ?? []) stack.push(c);
    }
  }
  const clusterMembers = new Map();
  for (const [id, rootId] of rootOf) {
    const p = master.posById.get(id);
    if (!p) continue;
    if (!clusterMembers.has(rootId)) clusterMembers.set(rootId, []);
    clusterMembers.get(rootId).push({ code: id, x: p.x, y: p.y });
  }
  const clusterList = [...clusterMembers.values()];
  assert.ok(
    clusterList.length > 1,
    `${domainId}: expected >1 L1 cluster, got ${clusterList.length} (cross-cluster assertion would be vacuous)`,
  );
  let minCrossDist = Infinity;
  for (let i = 0; i < clusterList.length; i += 1) {
    for (let j = i + 1; j < clusterList.length; j += 1) {
      for (const a of clusterList[i]) {
        for (const b of clusterList[j]) {
          minCrossDist = Math.min(minCrossDist, Math.hypot(b.x - a.x, b.y - a.y));
        }
      }
    }
  }
  let intraMin = Infinity;
  let intraPair = '';
  for (const members of clusterList) {
    for (let i = 0; i < members.length; i += 1) {
      for (let j = i + 1; j < members.length; j += 1) {
        const d = Math.hypot(members[j].x - members[i].x, members[j].y - members[i].y);
        if (d < intraMin) {
          intraMin = d;
          intraPair = `${members[i].code} x ${members[j].code}`;
        }
      }
    }
  }
  assert.ok(
    intraMin >= MIN_INTRA_CLUSTER_DIST - COORD_ROUNDING_EPSILON,
    `${domainId}: intra-cluster nodes too close (${intraMin.toFixed(2)}px < ` +
      `${MIN_INTRA_CLUSTER_DIST}px, ${intraPair})`,
  );

  const filteredEntities = activeEntities.map((e) => ({ ...e, kind: 'entity' }));
  const initSet = buildCollapsedSetForPreset(forest, forest.defaultPresetLevel);

  const gInit = buildAtlasCeladonEntityGraph({
    bundle,
    index,
    filteredEntities,
    activeTerm: filteredEntities[0],
    expandProperties: false,
    overlayRelations: false,
    showDeprecated: false,
    showAllLabels: false,
    diffOpByCode: new Map(),
    forest,
    collapsedIds: initSet,
  });

  assert.ok(
    gInit.data.nodes.length >= 6,
    `${domainId}: initial preset should display >=6 nodes (got ${gInit.data.nodes.length})`,
  );
  // Pure inheritance mode must have <= N inheritance edges (0 cross-tree business hairball edges!)
  assert.ok(
    gInit.edgeCount <= gInit.data.nodes.length,
    `${domainId}: pure inheritance mode must not include cross-tree hairball edges (${gInit.edgeCount} vs ${gInit.data.nodes.length})`,
  );

  const firstFolded = Array.from(initSet)[0];
  const expandedSet = expandForestNodeOneLayer(forest, initSet, firstFolded);
  const gExp = buildAtlasCeladonEntityGraph({
    bundle,
    index,
    filteredEntities,
    activeTerm: filteredEntities[0],
    expandProperties: false,
    overlayRelations: false,
    showDeprecated: false,
    showAllLabels: false,
    diffOpByCode: new Map(),
    forest,
    collapsedIds: expandedSet,
  });

  const gAll = buildAtlasCeladonEntityGraph({
    bundle,
    index,
    filteredEntities,
    activeTerm: filteredEntities[0],
    expandProperties: false,
    overlayRelations: false,
    showDeprecated: false,
    showAllLabels: false,
    diffOpByCode: new Map(),
    forest,
    collapsedIds: new Set(),
  });

  // The clearance rule the layout promises, checked per pair against the rendered radii: two nodes in
  // different L1 clusters keep CROSS_CLUSTER_CLEARANCE px of air between their circles. `style.size` is
  // the diameter the user actually sees (22 entity, 27 collapsed root, 30 virtual module), so a wrong
  // radius assumption inside the layout fails here instead of passing on a shared constant.
  let minClear = Infinity;
  const assertClusterClearance = (label, graph) => {
    let worstLabel = '';
    for (const a of graph.data.nodes) {
      for (const b of graph.data.nodes) {
        if (a.id === b.id) continue;
        const rootA = rootOf.get(a.id);
        const rootB = rootOf.get(b.id);
        if (!rootA || !rootB || rootA === rootB) continue;
        const clear =
          Math.hypot(b.style.x - a.style.x, b.style.y - a.style.y) -
          (a.style.size + b.style.size) / 2;
        if (clear < minClear) {
          minClear = clear;
          worstLabel = `${a.id} x ${b.id}`;
        }
      }
    }
    assert.ok(
      minClear >= CROSS_CLUSTER_CLEARANCE - COORD_ROUNDING_EPSILON,
      `${domainId}: ${label} cross-cluster clearance ${minClear.toFixed(2)}px < ` +
        `${CROSS_CLUSTER_CLEARANCE}px (${worstLabel})`,
    );
  };
  assertClusterClearance('initial preset', gInit);
  assertClusterClearance('+1 expand', gExp);
  assertClusterClearance('all expanded', gAll);

  // Existing real entity coordinates must be 100% invariant (0.00px drift) across L1/L2 -> +1 expand -> ALL
  const allPos = new Map(
    gAll.data.nodes.map((n) => [n.id, [n.style.x, n.style.y]]),
  );
  for (const n of gInit.data.nodes) {
    if (String(n.id).startsWith('vmod::')) continue;
    assert.deepEqual(
      [n.style.x, n.style.y],
      allPos.get(n.id),
      `${domainId}: initial preset coordinate drifted for ${n.id}`,
    );
  }
  for (const n of gExp.data.nodes) {
    if (String(n.id).startsWith('vmod::')) continue;
    assert.deepEqual(
      [n.style.x, n.style.y],
      allPos.get(n.id),
      `${domainId}: +1 expand coordinate drifted for ${n.id}`,
    );
  }

  // Optional toggles: overlayRelations & expandProperties
  const gWithOverlayAndProps = buildAtlasCeladonEntityGraph({
    bundle,
    index,
    filteredEntities,
    activeTerm: filteredEntities[0],
    expandProperties: true,
    overlayRelations: true,
    showDeprecated: false,
    showAllLabels: false,
    diffOpByCode: new Map(),
    forest,
    collapsedIds: new Set(),
  });
  assert.ok(
    gWithOverlayAndProps.edgeCount > gAll.edgeCount,
    `${domainId}: overlayRelations should add cross-tree business edges`,
  );
  assert.ok(
    gWithOverlayAndProps.propertyNodeCount > 0,
    `${domainId}: expandProperties should add data-property satellite nodes`,
  );

  console.log(
    `PASS ${domainId}: treeCards=${treeFocus.cards.length}, capsules=${capsuleGraph.entityNodeCount}n/${capsuleGraph.edgeCount}e, ` +
      `celadon(${spanW.toFixed(1)}x${spanH.toFixed(1)}) clusters=${clusterList.length} minCross=${minCrossDist.toFixed(1)}px ` +
      `minClear=${minClear.toFixed(2)}px intraMin=${intraMin.toFixed(2)}px ` +
      `zoom(${zoomText}) init=${gInit.data.nodes.length}n(${gInit.edgeCount}e) -> +1=${gExp.data.nodes.length}n -> ` +
      `ALL=${gAll.entityNodeCount}n(${gAll.edgeCount}e, +props=${gWithOverlayAndProps.propertyNodeCount}) [0.00px drift]`,
  );
}
