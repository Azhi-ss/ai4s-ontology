import { expect, type Page } from '@playwright/test';

export async function runBuilderLayeredReviewAndGraphModalE2E(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByTestId('nav-chat').click();
  await page.getByTestId('agent-card-builder').click();
  await expect(page.getByTestId('ontology-builder-workspace')).toBeVisible();

  // Start a clean cold-start session to exercise L1 -> L2 -> L3 + Relation hierarchy
  await page.getByTestId('btn-new-builder-session').click();
  await page.getByTestId('builder-mode-cold-start').click();
  await page.getByTestId('builder-cold-domain-name-input').fill('复合封装体系');
  await page
    .getByTestId('builder-chat-input')
    .fill('从零构建复合封装体系通用本体，你自己挑开放获取论文直接抽完初稿给我看');
  await page.getByTestId('btn-builder-send').click();

  const treeSummary = page.getByTestId('builder-tree-summary');
  await expect(treeSummary).toBeVisible({ timeout: 25_000 });
  await expect(treeSummary).toContainText('已选新增 +5 / 5 项');
  expect(await page.locator('button.btn-primary').count()).toBeLessThanOrEqual(1);

  // 1. Verify summary pills are interactive buttons & graph layer highlight filter works in place
  const l1SummaryBtn = page.getByTestId('btn-summary-level-1');
  const l2SummaryBtn = page.getByTestId('btn-summary-level-2');
  const l3SummaryBtn = page.getByTestId('btn-summary-level-3');
  await expect(l1SummaryBtn).toHaveText('L1: 1');
  await expect(l2SummaryBtn).toHaveText('L2: 2');
  await expect(l3SummaryBtn).toHaveText('L3: 1');
  await expect(page.getByTestId('btn-summary-kind-entity')).toHaveText('实体 4');
  await expect(page.getByTestId('btn-summary-kind-relation')).toHaveText('关系 1');

  const previewGraph = page.getByTestId('builder-graph-canvas');
  await expect(previewGraph).toHaveAttribute('data-engine', 'antv-g6');
  await expect(previewGraph).toHaveAttribute('data-mode', 'entity');
  await expect(previewGraph.locator('canvas').first()).toBeVisible();
  await page.getByTestId('btn-compact-depth-l1').click();
  await expect(page.getByTestId('btn-compact-depth-l1')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('btn-compact-depth-l2').click();
  await expect(page.getByTestId('btn-compact-depth-l2')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('btn-compact-depth-all').click();
  await expect(page.getByTestId('btn-compact-depth-all')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('btn-compact-fit-view').click();

  // 2. Click "大图展开" -> wide graph modal opens with shared 3-lens Atlas stage + AtlasTermInspector
  await page.getByTestId('btn-expand-builder-graph').click();
  const graphModal = page.getByTestId('builder-graph-modal');
  await expect(graphModal).toBeVisible();
  expect(await page.locator('button.btn-primary').count()).toBeLessThanOrEqual(1);

  const modalGraph = page.getByTestId('builder-modal-graph-canvas');
  await expect(modalGraph).toBeVisible();
  await expect(modalGraph).toHaveAttribute('data-engine', 'antv-g6');
  await expect(modalGraph.locator('canvas').first()).toBeVisible();

  await graphModal.getByTestId('btn-depth-l2').click();
  await expect(graphModal.getByTestId('btn-depth-l2')).toHaveAttribute('aria-pressed', 'true');
  await graphModal.getByTestId('btn-depth-all').click();

  const modalAllLabelsChk = graphModal.getByTestId('toggle-show-all-labels');
  await modalAllLabelsChk.check();
  await expect(modalAllLabelsChk).toBeChecked();

  // Switch across both lenses inside modal (tree -> entity) and confirm removed connections tab is absent
  await expect(graphModal.getByTestId('btn-atlas-focus-selected')).toHaveCount(0);
  await graphModal.getByTestId('btn-atlas-lens-tree').click();
  await expect(graphModal.getByTestId('atlas-orthogonal-tree-view')).toBeVisible();
  await graphModal.getByTestId('btn-atlas-mode-full').click();
  await expect(modalGraph).toHaveAttribute('data-mode', 'entity');

  // Reused AtlasTermInspector shows term info & draft status without governance buttons
  const modalInspector = graphModal.getByTestId('atlas-detail-panel');
  await expect(modalInspector).toContainText('制造与工艺活动');
  await expect(graphModal.getByTestId('builder-modal-draft-status')).toContainText('本次新增');
  await expect(graphModal.getByTestId('btn-propose-from-node')).toHaveCount(0);
  await expect(graphModal.getByTestId('btn-ask-from-node')).toHaveCount(0);

  // Switch to wide-screen layered review table inside modal, then back to graph
  await page.getByTestId('btn-modal-view-table').click();
  await expect(graphModal.getByTestId('builder-layered-review-table')).toBeVisible();
  await page.getByTestId('btn-modal-view-graph').click();
  await expect(modalGraph).toBeVisible();

  // Press Escape to close wide graph modal
  await page.keyboard.press('Escape');
  await expect(graphModal).toBeHidden();

  // 3. Click "L1: 1" in summary -> jumps directly to 词项与复核 Tab locked on L1 layered review table
  await l1SummaryBtn.click();
  await expect(page.getByTestId('builder-tab-terms')).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await expect(page.getByTestId('btn-builder-terms-mode-layered')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(page.getByTestId('btn-layered-level-1')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(page.getByTestId('btn-layered-level-1')).toContainText('L1 (1)');
  await expect(page.getByTestId('btn-layered-level-1')).toContainText('1/1');
  await expect(page.getByTestId('layered-current-selection-count')).toContainText(
    '本层已勾选 1 / 1',
  );

  const reviewTable = page.getByTestId('builder-layered-review-table');
  await expect(reviewTable).toContainText('制造与工艺活动');
  await expect(reviewTable).toContainText('ManufacturingActivityRoot');

  // 4. Drill down from L1 root -> L2 children -> L3 grandchild with breadcrumbs & parent paths
  const drillL2Btn = page.getByTestId('btn-drill-children-ManufacturingActivityRoot');
  await expect(drillL2Btn).toContainText('下级 L2 (2)');
  await drillL2Btn.click();

  await expect(page.getByTestId('btn-layered-level-2')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  const breadcrumb = page.getByTestId('layered-drilldown-breadcrumb');
  await expect(breadcrumb).toBeVisible();
  await expect(breadcrumb).toContainText('L1: 制造与工艺活动');
  await expect(breadcrumb).toContainText('L2 子类 (2)');
  await expect(page.getByTestId('layered-current-selection-count')).toContainText(
    '本层已勾选 2 / 2',
  );
  await expect(
    page.locator('[data-testid^="layered-parent-path-ThermalConditioningStage"]').first(),
  ).toContainText('制造与工艺活动 › 受控热调质工序');

  // Drill deeper from L2 ThermalConditioningStage -> L3 ControlledAtmosphereStep
  const drillL3Btn = page
    .locator('[data-testid^="btn-drill-children-ThermalConditioningStage"]')
    .first();
  await expect(drillL3Btn).toContainText('下级 L3 (1)');
  await drillL3Btn.click();
  await expect(page.getByTestId('btn-layered-level-3')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(breadcrumb).toContainText('L1: 制造与工艺活动');
  await expect(breadcrumb).toContainText('L3 子类 (1)');
  await expect(
    page.locator('[data-testid^="layered-parent-path-ControlledAtmosphereStep"]').first(),
  ).toContainText('制造与工艺活动 › 受控热调质工序');

  // Step back to L2 and view full L2, then click "确认本层，进入下一层 L3"
  await page.getByTestId('btn-drilldown-back-parent').click();
  await expect(page.getByTestId('btn-layered-level-2')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await page.getByTestId('btn-drilldown-show-full-level').click();
  await expect(breadcrumb).toHaveCount(0);

  const nextStepBtn = page.getByTestId('btn-layered-next-step');
  await expect(nextStepBtn).toHaveText('确认本层，进入下一层 L3');
  await nextStepBtn.click();
  await expect(page.getByTestId('btn-layered-level-3')).toHaveAttribute(
    'aria-pressed',
    'true',
  );

  // 5. Uncheck leaf term in L3 -> syncs level count, total count, and graph summary count
  const l3LeafChk = page
    .locator('[data-testid^="chk-builder-term-ControlledAtmosphereStep"]')
    .first();
  await l3LeafChk.uncheck();
  await expect(page.getByTestId('layered-current-selection-count')).toContainText(
    '本层已勾选 0 / 1',
  );
  await expect(page.getByTestId('builder-term-selection-summary')).toContainText(
    '已选 4 / 共 5 项',
  );
  await expect(page.getByTestId('btn-layered-level-3')).toContainText('0/1');

  // Advance from deepest entity level L3 -> 关系 (1) review table showing 源实体 → 目标实体
  await expect(nextStepBtn).toContainText('继续审核：关系 (1)');
  await nextStepBtn.click();
  await expect(page.getByTestId('btn-layered-kind-relation')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(reviewTable).toContainText('源实体 → 目标实体');
  await expect(reviewTable).toContainText('衔接后续控制段');
  await expect(reviewTable).toContainText('precedesProcessStep');
  await expect(reviewTable).toContainText('受控热调质工序');
  await expect(reviewTable).toContainText('L2');

  // Switch back to 图谱预览 -> verify summary count reflects +4 / 5 项 & mobile 390px zero overflow
  await page.getByTestId('builder-tab-graph').click();
  await expect(page.getByTestId('builder-tree-summary')).toContainText(
    '已选新增 +4 / 5 项',
  );

  for (const [w, h] of [
    [1440, 900],
    [390, 844],
  ]) {
    await page.setViewportSize({ width: w, height: h });
    await page.getByTestId('builder-tab-terms').click();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected zero overflow in layered review table at ${w}px`).toBe(
      false,
    );
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
