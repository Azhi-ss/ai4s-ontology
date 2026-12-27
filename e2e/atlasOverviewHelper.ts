import { expect, type Page } from '@playwright/test';
import { expectAtlasValue, selectAtlasOption } from './atlasSelectHelper';
import { fetchDomainBundleInfo } from './domainContextHelper';

export async function runAtlasFullOverviewAndFocusE2E(page: Page) {
  const aluInfo = await fetchDomainBundleInfo(page.request, 'alu');
  const activeAluCount = aluInfo.bundle.entity_types.filter(
    (e) => e.lifecycle_status !== 'deprecated',
  ).length;

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByTestId('nav-atlas').click();
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'alu');
  await expectAtlasValue(page.getByTestId('version-selector'), aluInfo.head_version);
  await expect(page.getByTestId('atlas-m-filter-all')).toHaveAttribute('aria-pressed', 'true');

  const graphPanel = page.locator('.atlas-graph-panel');
  const treeLensBtn = page.getByTestId('btn-atlas-lens-tree');
  const relLensBtn = page.getByTestId('btn-atlas-focus-selected');
  const entityLensBtn = page.getByTestId('btn-atlas-mode-full');

  // 1. Default lens is Lens 1 (`继承与属性树` orthogonal property cards)
  await expect(treeLensBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(relLensBtn).toHaveAttribute('aria-pressed', 'false');
  await expect(entityLensBtn).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('atlas-orthogonal-tree-view')).toBeVisible();
  await expect(graphPanel).toContainText('父类 · 子类 · 后代 · 属性');

  // 2. Switch to Lens 2 (`实体关系图` celadon rounded-rect capsules for active entity)
  await page.getByTestId('atlas-search-input').fill('工艺执行');
  await page.getByTestId('atlas-tree').getByText('工艺执行', { exact: true }).first().click();
  await page.getByTestId('atlas-search-input').fill('');

  await relLensBtn.click();
  await expect(relLensBtn).toHaveAttribute('aria-pressed', 'true');
  const graphCanvas = page.getByTestId('atlas-echarts-canvas');
  await expect(graphCanvas).toBeVisible();
  await expect(graphCanvas).toHaveAttribute('data-engine', 'antv-g6');
  await expect(graphCanvas).toHaveAttribute('data-mode', 'connections');
  const capsuleCount = Number(await graphCanvas.getAttribute('data-entity-count'));
  expect(capsuleCount).toBeGreaterThan(1);
  expect(capsuleCount).toBeLessThan(40);
  await expect(graphPanel).toContainText('围绕「工艺执行」');

  // 3. Switch to Lens 3 (`实体类型` pure-inheritance celadon cluster with L1 / L2 / 全量 presets)
  await entityLensBtn.click();
  await expect(entityLensBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(graphCanvas).toHaveAttribute('data-mode', 'entity');

  // Click `全量` -> all active entities, pure inheritance edges (<= active count, NOT hairball)
  await page.getByTestId('btn-depth-all').click();
  await expect(page.getByTestId('btn-depth-all')).toHaveAttribute('aria-pressed', 'true');
  await expect(graphCanvas).toHaveAttribute('data-entity-count', String(activeAluCount));
  const pureInhEdges = Number(await graphCanvas.getAttribute('data-edge-count'));
  expect(pureInhEdges).toBeLessThanOrEqual(activeAluCount);

  // Click `L1` -> collapses down to root layer (< 15 entities)
  await page.getByTestId('btn-depth-l1').click();
  await expect(page.getByTestId('btn-depth-l1')).toHaveAttribute('aria-pressed', 'true');
  const l1Count = Number(await graphCanvas.getAttribute('data-entity-count'));
  expect(l1Count).toBeGreaterThan(0);
  expect(l1Count).toBeLessThan(15);

  // Click `全量` and toggle `叠加跨树关系` + `展开属性节点`
  await page.getByTestId('btn-depth-all').click();
  const overlayChk = page.getByTestId('toggle-overlay-relations');
  await overlayChk.check();
  const withRelEdges = Number(await graphCanvas.getAttribute('data-edge-count'));
  expect(withRelEdges).toBeGreaterThan(pureInhEdges);
  await overlayChk.uncheck();

  const expandPropsChk = page.getByTestId('toggle-expand-properties');
  await expandPropsChk.check();
  const propCount = Number(await graphCanvas.getAttribute('data-property-count'));
  expect(propCount).toBeGreaterThan(0);
  await expandPropsChk.uncheck();

  // 4. M1–M8 top-level module filter (`M2 制备与工艺`) dynamically filters entities and `全部` restores full count
  await page.getByTestId('atlas-m-filter-M2').click();
  const stageEntityCount = Number(await graphCanvas.getAttribute('data-entity-count'));
  expect(stageEntityCount).toBeGreaterThan(0);
  expect(stageEntityCount).toBeLessThan(activeAluCount);
  await page.getByTestId('atlas-m-filter-all').click();
  await expect(graphCanvas).toHaveAttribute('data-entity-count', String(activeAluCount));
}
