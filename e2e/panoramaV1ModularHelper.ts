import { expect, type Page } from '@playwright/test';
import { expectAtlasValue, selectAtlasOption } from './atlasSelectHelper';

export async function runPanoramaV1ModularE2E(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  // 1. Panorama default view: Standards L0 Skeleton + toggleable domain entities + Drawer
  await expect(page.getByTestId('nav-panorama')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('domain-selector')).toHaveCount(0);
  await expect(page.getByTestId('version-selector')).toHaveCount(0);
  await expect(page.locator('.header-scope-hint')).toHaveCount(0);
  await expect(page.getByRole('button', { name: '成熟度' })).toHaveCount(0);
  await expect(page.getByTestId('panorama-title')).toHaveText('AI for Science Ontology');
  await expect(page.getByTestId('panorama-view-standards')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('panorama-standards-view')).toBeVisible();

  // Pure L0 default: entity cards hidden until toggled on
  const entitiesToggle = page.getByTestId('panorama-domain-entities-toggle');
  await expect(entitiesToggle).toHaveAttribute('aria-pressed', 'false');
  await expect(page.locator('[data-testid^="panorama-std-entity-"]')).toHaveCount(0);

  // Toggle domain entities on -> CHAMEO entity cards, SVG curves & detail drawer work
  await entitiesToggle.click();
  await expect(entitiesToggle).toHaveAttribute('aria-pressed', 'true');
  const chameoSvg = page.getByTestId('panorama-std-svg');
  await expect(chameoSvg).toBeVisible();
  const chameoPaths = await chameoSvg.locator('path').count();
  expect(chameoPaths).toBeGreaterThan(5);

  await page.getByTestId('panorama-std-entity-chameo:CharacterizationInstrument').click();
  const drawer = page.getByTestId('panorama-std-drawer');
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText('CHAMEO');
  await page.getByTestId('panorama-std-drawer-close').click();
  await expect(drawer).toBeHidden();

  // Toggle back to pure L0
  await entitiesToggle.click();
  await expect(entitiesToggle).toHaveAttribute('aria-pressed', 'false');
  await expect(page.locator('[data-testid^="panorama-std-entity-"]')).toHaveCount(0);

  // 2. Switch to Mounted Domain Graphs view: verify OW-36 Material World Model strip + M1-M8 grid
  await page.getByTestId('panorama-view-mounted').click();
  await expect(page.getByTestId('panorama-view-mounted')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('panorama-mounted-view')).toBeVisible();
  await expect(page.getByTestId('panorama-world-model-strip')).toBeVisible();
  await expect(page.getByTestId('panorama-wm-card-steel')).toBeVisible();
  await expect(page.getByTestId('panorama-wm-card-lfp')).toBeVisible();
  for (const mod of ['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8']) {
    await expect(page.getByTestId(`panorama-module-${mod}`)).toBeVisible();
  }
  await expect(page.getByTestId('panorama-card-steel-M2')).toBeVisible();
  await expect(page.getByTestId('panorama-card-alu-M2')).toBeVisible();
  await expect(page.getByTestId('panorama-card-lfp-M2')).toBeVisible();
  await expect(page.getByTestId('panorama-module-count-M5')).toHaveText('暂无领域图谱');

  // 3. OW-36: Material World Model card -> Atlas unified full-graph view (`all` / 全部融合大图)
  await page.getByTestId('panorama-wm-atlas-steel').click();
  await expect(page.getByTestId('nav-atlas')).toHaveAttribute('aria-current', 'page');
  await expectAtlasValue(page.getByTestId('domain-selector'), 'steel');
  await expect(page.getByTestId('atlas-m-filter-all')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('atlas-world-model-bar')).toContainText('材料统一融合大图');
  for (const mod of ['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8']) {
    const pill = page.getByTestId(`atlas-m-filter-${mod}`);
    await expect(pill).toBeVisible();
    await expect(pill).not.toContainText(mod);
  }
  await expect(page.getByTestId('atlas-m-filter-M1')).toContainText('成分与配方');
  await expect(page.getByTestId('atlas-m-filter-M2')).toContainText('制备与工艺');
  const inspectorBadge = page.getByTestId('atlas-inspector-module-badge');
  await expect(inspectorBadge).toBeVisible();
  await expect(page.getByTestId('atlas-inspector-partition-maturity')).toBeVisible();
  await expect(page.getByTestId('atlas-module-select')).toBeVisible();

  // 4. OW-37: Clicking unbuilt M5 on steel World Model card opens Builder in INCREMENTAL FUSION mode
  await page.getByTestId('nav-panorama').click();
  await page.getByTestId('panorama-view-mounted').click();
  await page.getByTestId('panorama-wm-part-steel-M5').click();
  await expect(page.getByTestId('nav-chat')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('builder-target-picker')).toBeVisible();
  await expect(page.getByTestId('builder-mode-incremental')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-module-pill-M5')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-module-mode-indicator')).toContainText('统一大图');
  await expect(page.getByTestId('builder-module-mode-indicator')).toContainText('增量融合');

  // OW-33 + OW-37: Multi-select M1 + M2 + M5 on existing steel -> still incremental fusion on one unified graph
  await selectAtlasOption(page, page.getByTestId('builder-target-domain-select'), 'steel');
  await page.getByTestId('builder-module-pill-M1').click();
  await page.getByTestId('builder-module-pill-M2').click();
  await expect(page.getByTestId('builder-module-pill-M1')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-module-pill-M2')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-module-pill-M5')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-module-mode-indicator')).toContainText('T-Box');
  await page.getByTestId('builder-create-session-confirm').click();
  if ((await page.getByTestId('btn-toggle-builder-sessions').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-builder-sessions').click();
  }
  await expect(page.getByTestId('builder-session-list')).toContainText('[成分与配方+制备与工艺+服役表现]');

  // OW-33: Cold-start new material (钙钛矿) supports 8-of-8 multi-selection via preset
  await page.getByTestId('btn-new-builder-session').click();
  await page.getByTestId('builder-mode-cold-start').click();
  await page.getByTestId('builder-cold-domain-name-input').fill('钙钛矿');
  await page.getByTestId('builder-preset-all8').click();
  for (const mod of ['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8']) {
    await expect(page.getByTestId(`builder-module-pill-${mod}`)).toHaveAttribute('aria-pressed', 'true');
  }
  await expect(page.getByTestId('builder-module-mode-indicator')).toContainText('从零新建「钙钛矿」统一大图');

  // 5. OW-34: Panorama -> QA opens material-wide unified knowledge base (NO single-module lock or redirect!)
  await page.getByTestId('nav-panorama').click();
  await page.getByTestId('panorama-view-mounted').click();
  await page.getByTestId('panorama-wm-qa-steel').click();
  await expect(page.getByTestId('qa-scope-selector')).toBeVisible();
  await expect(page.getByTestId('qa-scope-unified-overview')).toBeVisible();
  await expect(page.getByTestId('qa-scope-module-M2')).toHaveCount(0);
  await expect(page.getByTestId('qa-scope-selector')).not.toContainText('必选单一模块');

  const chatInput = page.getByTestId('agent-chat-input');
  await chatInput.fill('钢铁的金相与XRD物相表征以及热轧工艺有什么关联？');
  await page.getByTestId('btn-agent-send').click();
  await expect(page.getByTestId('qa-locked-scope-badge')).toContainText('钢铁');
  await expect(page.getByTestId('qa-locked-scope-badge')).toContainText('全域知识库');
  await expect(page.getByTestId('agent-turn-metrics').first()).toBeVisible({ timeout: 25_000 });
  await expect(page.getByTestId('qa-redirect-card')).toHaveCount(0);

  // Mobile 390x844: Panorama & QA zero horizontal overflow
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByTestId('nav-panorama').click();
  await expect(page.getByTestId('panorama-standards-view')).toBeVisible();
  const overflowStd = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1,
  );
  expect(overflowStd).toBe(false);
  await page.getByTestId('panorama-view-mounted').click();
  await expect(page.getByTestId('panorama-mounted-view')).toBeVisible();
  const overflowMounted = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1,
  );
  expect(overflowMounted).toBe(false);

  await page.getByTestId('panorama-wm-qa-steel').click();
  const mobLockedBar = page.getByTestId('qa-scope-locked-bar');
  await expect(mobLockedBar).toBeVisible();
  await expect(mobLockedBar).toContainText('钢铁');
  await expect(mobLockedBar).toContainText('全域知识库');
  const overflowMobQa = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1,
  );
  expect(overflowMobQa).toBe(false);
}
