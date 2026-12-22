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
  assert.ok(
    spanW <= 1400 && spanH <= 1400,
    `${domainId}: celadon bounds (${spanW}x${spanH}) too wide`,
  );

  // Check circle-center separation (>= 18px across all entities)
  const pts = activeEntities.map((e) => ({
    code: e.code,
    ...master.posById.get(e.code),
  }));
  for (let i = 0; i < pts.length; i += 1) {
    for (let j = i + 1; j < pts.length; j += 1) {
      const d = Math.hypot(pts[j].x - pts[i].x, pts[j].y - pts[i].y);
      assert.ok(
        d >= 18,
        `${domainId}: celadon circles too close (${d.toFixed(1)}px) between ${pts[i].code} and ${pts[j].code}`,
      );
    }
  }

  // Adaptive L1 cluster clearance (`repulsion-scaled`): sibling clusters must not overlap even
  // when every cluster is fully expanded. One bounding circle per root subtree; gap must be >= 0.
  const rootOf = new Map();
  for (const rootId of forest.rootIds) {
    const stack = [rootId];
    while (stack.length > 0) {
      const id = stack.pop();
      rootOf.set(id, rootId);
      for (const c of forest.nodesById.get(id)?.childIds ?? []) stack.push(c);
    }
  }
  const circles = new Map();
  for (const [id, rootId] of rootOf) {
    const p = master.posById.get(id);
    const c = master.posById.get(rootId);
    if (!p || !c) continue;
    const r = Math.max(24, Math.hypot(p.x - c.x, p.y - c.y) + 11);
    const cur = circles.get(rootId) ?? { x: c.x, y: c.y, r: 0 };
    cur.r = Math.max(cur.r, r);
    circles.set(rootId, cur);
  }
  const circleList = [...circles.values()];
  let minClusterGap = Infinity;
  for (let i = 0; i < circleList.length; i += 1) {
    for (let j = i + 1; j < circleList.length; j += 1) {
      const d = Math.hypot(
        circleList[j].x - circleList[i].x,
        circleList[j].y - circleList[i].y,
      );
      minClusterGap = Math.min(minClusterGap, d - circleList[i].r - circleList[j].r);
    }
  }
  assert.ok(
    minClusterGap >= 0,
    `${domainId}: expanded L1 clusters overlap (min gap ${minClusterGap.toFixed(1)}px)`,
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
    `PASS ${domainId}: treeCards=${treeFocus.cards.length}, capsules=${capsuleGraph.entityNodeCount}n/${capsuleGraph.edgeCount}e, celadon(${spanW}x${spanH}) clusterGap=${minClusterGap.toFixed(1)} init=${gInit.data.nodes.length}n(${gInit.edgeCount}e) -> +1=${gExp.data.nodes.length}n -> ALL=${gAll.entityNodeCount}n(${gAll.edgeCount}e, +props=${gWithOverlayAndProps.propertyNodeCount}) [0.00px drift]`,
  );
}
