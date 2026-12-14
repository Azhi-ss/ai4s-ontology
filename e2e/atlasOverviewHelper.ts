import { expect, type Page } from '@playwright/test';

export async function runAtlasFullOverviewAndFocusE2E(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByTestId('nav-atlas').click();
  await page.getByTestId('domain-selector').selectOption('steel');
  await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
  await expect(page.getByTestId('stage-filter-all')).toHaveAttribute('aria-pressed', 'true');

  const graphPanel = page.locator('.atlas-graph-panel');
  const graphCanvas = page.getByTestId('atlas-echarts-canvas');
  await expect(graphCanvas).toBeVisible();

  await expect(graphPanel).toContainText('关系图 · 112 / 112 实体（384 连线）');
  await expect(graphPanel).not.toContainText('29 / 425');
  await expect(graphCanvas).toHaveAttribute('data-mode', 'full');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '112');
  await expect(graphCanvas).toHaveAttribute('data-entity-count', '112');
  await expect(graphCanvas).toHaveAttribute('data-edge-count', '384');

  const fullModeBtn = page.getByTestId('btn-atlas-mode-full');
  const focusModeBtn = page.getByTestId('btn-atlas-focus-selected');
  await expect(fullModeBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(focusModeBtn).toHaveAttribute('aria-pressed', 'false');
  await expect(graphPanel.getByRole('button', { name: '重置中心' })).toHaveCount(0);

  await page.getByTestId('atlas-tree').getByText('试样', { exact: true }).first().click();
  await expect(page.getByTestId('atlas-detail-panel')).toContainText('试样');
  await expect(page.getByTestId('atlas-detail-panel')).toContainText('Sample');
  await expect(graphPanel).toContainText('关系图 · 112 / 112 实体（384 连线）');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '112');

  await page.getByTestId('stage-filter-process').click();
  await expect(page.getByTestId('stage-filter-process')).toHaveAttribute('aria-pressed', 'true');
  const filteredEntityCount = Number(await graphCanvas.getAttribute('data-entity-count'));
  expect(filteredEntityCount).toBeGreaterThan(0);
  expect(filteredEntityCount).toBeLessThan(112);
  await expect(graphPanel).toContainText(`关系图 · ${filteredEntityCount} / 112 实体`);

  await page.getByTestId('stage-filter-all').click();
  await expect(graphPanel).toContainText('关系图 · 112 / 112 实体（384 连线）');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '112');

  const expandPropsChk = page.getByTestId('toggle-expand-properties');
  await expect(expandPropsChk).not.toBeChecked();
  await expandPropsChk.check();
  await expect(expandPropsChk).toBeChecked();
  await expect(graphPanel).toContainText('关系图 · 112 / 112 实体 + 110 属性（537 连线）');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '222');
  await expect(graphCanvas).toHaveAttribute('data-property-count', '110');
  await expect(graphCanvas).toHaveAttribute('data-edge-count', '537');

  await expandPropsChk.uncheck();
  await expect(expandPropsChk).not.toBeChecked();
  await expect(graphPanel).toContainText('关系图 · 112 / 112 实体（384 连线）');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '112');

  await page.getByTestId('atlas-search-input').fill('ProcessExecution');
  await page.getByTestId('atlas-tree').getByText('工艺执行', { exact: true }).first().click();
  await page.getByTestId('atlas-search-input').fill('');

  await focusModeBtn.click();
  await expect(focusModeBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(fullModeBtn).toHaveAttribute('aria-pressed', 'false');
  await expect(graphCanvas).toHaveAttribute('data-mode', 'focus');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '29');
  await expect(graphPanel).toContainText('邻域聚焦 · 29 节点（围绕 工艺执行）');
  await expect(graphPanel.getByRole('button', { name: '重置中心' })).toHaveCount(0);

  await focusModeBtn.click();
  await expect(focusModeBtn).toHaveAttribute('aria-pressed', 'false');
  await expect(fullModeBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(graphCanvas).toHaveAttribute('data-mode', 'full');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '112');
  await expect(graphPanel).toContainText('关系图 · 112 / 112 实体（384 连线）');

  await focusModeBtn.click();
  await expect(graphCanvas).toHaveAttribute('data-mode', 'focus');
  await fullModeBtn.click();
  await expect(focusModeBtn).toHaveAttribute('aria-pressed', 'false');
  await expect(fullModeBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(graphCanvas).toHaveAttribute('data-node-count', '112');
}
