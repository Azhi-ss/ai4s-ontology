import { expect, type Page } from '@playwright/test';

export async function runPanoramaV1ModularE2E(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  // 1. Panorama View 1: Mounted Domain Graphs (default view)
  await expect(page.getByTestId('nav-panorama')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('domain-selector')).toHaveCount(0);
  await expect(page.getByTestId('version-selector')).toHaveCount(0);
  await expect(page.locator('.header-scope-hint')).toHaveCount(0);
  await expect(page.getByRole('button', { name: '成熟度' })).toHaveCount(0);
  await expect(page.getByTestId('panorama-title')).toHaveText('材料学顶层全景本体 V1.0');
  await expect(page.getByTestId('panorama-view-mounted')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('panorama-mounted-view')).toBeVisible();

  // Verify M1-M5 and M6-M8 containers + legacy 3 domains mounted on M2 + M5 unbuilt empty state
  for (const mod of ['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8']) {
    await expect(page.getByTestId(`panorama-module-${mod}`)).toBeVisible();
  }
  await expect(page.getByTestId('panorama-card-steel-M2')).toBeVisible();
  await expect(page.getByTestId('panorama-card-alu-M2')).toBeVisible();
  await expect(page.getByTestId('panorama-card-lfp-M2')).toBeVisible();
  await expect(page.getByTestId('panorama-module-empty-M5')).toBeVisible();
  await expect(page.getByTestId('panorama-card-steel-M5')).toHaveCount(0);

  // 2. Panorama View 2: Standards Reference View (CHAMEO / SOSA / Pure L0 + Drawer)
  await page.getByTestId('panorama-view-standards').click();
  await expect(page.getByTestId('panorama-standards-view')).toBeVisible();
  await expect(page.getByTestId('panorama-std-mode-chameo')).toHaveAttribute('aria-pressed', 'true');
  const chameoSvg = page.getByTestId('panorama-std-svg');
  await expect(chameoSvg).toBeVisible();
  const chameoPaths = await chameoSvg.locator('path').count();
  expect(chameoPaths).toBeGreaterThan(5);

  // Click entity card -> right detail drawer opens
  await page.getByTestId('panorama-std-entity-chameo:CharacterizationInstrument').click();
  const drawer = page.getByTestId('panorama-std-drawer');
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText('CHAMEO');
  await page.getByTestId('panorama-std-drawer-close').click();
  await expect(drawer).toBeHidden();

  // Click blank zone -> drawer opens with blank rationale
  await page.getByTestId('panorama-std-blank-M5').click();
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText('留白');
  await page.getByTestId('panorama-std-drawer-close').click();
  await expect(drawer).toBeHidden();

  // Switch to SOSA mode -> SOSA entity cards appear and SVG updates
  await page.getByTestId('panorama-std-mode-sosa').click();
  await expect(page.getByTestId('panorama-std-mode-sosa')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('panorama-std-entity-sosa:Sensor')).toBeVisible();
  const sosaPaths = await page.getByTestId('panorama-std-svg').locator('path').count();
  expect(sosaPaths).toBeGreaterThan(5);

  // Switch to Pure L0 -> module cards, prose notes & SVG curves hidden (pure skeleton matching prototype)
  await page.getByTestId('panorama-std-mode-pure').click();
  await expect(page.getByTestId('panorama-std-mode-pure')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('panorama-std-svg')).toHaveCount(0);
  await expect(page.locator('[data-testid^="panorama-std-entity-"]')).toHaveCount(0);
  await expect(page.locator('.pano-pure-slot-note')).toHaveCount(0);

  // Return to View 1 and verify deep-links into Atlas, Builder & QA
  await page.getByTestId('panorama-view-mounted').click();
  await expect(page.getByTestId('panorama-card-steel-M2')).toBeVisible();

  // 3. View 1 -> Atlas deep-link (`查看图谱` switches domain & filters M2)
  await page.getByTestId('panorama-card-atlas-steel-M2').click();
  await expect(page.getByTestId('nav-atlas')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('domain-selector')).toHaveValue('steel');
  await expect(page.getByTestId('atlas-m-filter-M2')).toHaveAttribute('aria-pressed', 'true');
  for (const mod of ['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8']) {
    const pill = page.getByTestId(`atlas-m-filter-${mod}`);
    await expect(pill).toBeVisible();
    await expect(pill).not.toContainText(mod);
  }
  await expect(page.getByTestId('atlas-m-filter-M1')).toContainText('成分与配方');
  await expect(page.getByTestId('atlas-m-filter-M2')).toContainText('制备与工艺');
  const inspectorBadge = page.getByTestId('atlas-inspector-module-badge');
  await expect(inspectorBadge).toBeVisible();
  await expect(inspectorBadge).not.toContainText(/^M[1-8]\b/);
  await expect(page.getByTestId('atlas-module-select')).toBeVisible();
  await page.getByTestId('atlas-m-filter-all').click();
  await expect(page.getByTestId('atlas-m-filter-all')).toHaveAttribute('aria-pressed', 'true');

  // 4. View 1 -> Builder deep-link (`+ 在此模块新建材料本体` on M5)
  await page.getByTestId('nav-panorama').click();
  await page.getByTestId('panorama-create-module-M5').click();
  await expect(page.getByTestId('nav-chat')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('builder-target-picker')).toBeVisible();
  await expect(page.getByTestId('builder-module-pill-M5')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-module-mode-indicator')).toContainText('冷启动');

  // Also test creating a locked single-module Builder session (steel + M2) and verify bypass pill removed
  await expect(page.getByTestId('builder-module-pill-all')).toHaveCount(0);
  await page.getByTestId('builder-target-domain-select').selectOption('steel');
  await page.getByTestId('builder-module-pill-M2').click();
  await expect(page.getByTestId('builder-module-mode-indicator')).toContainText('增量扩充');
  await page.getByTestId('builder-create-session-confirm').click();
  await expect(page.getByTestId('builder-session-list')).toContainText('[M2 制备与工艺]');
  await expect(page.getByTestId('builder-module-boundary-preview')).toBeVisible();

  // 5. View 1 -> QA locked to (steel, M2) -> verify bypass pill removed & cross-module redirects (`mounted` & `unbuilt`)
  await page.getByTestId('nav-panorama').click();
  await page.getByTestId('panorama-card-qa-steel-M2').click();
  await expect(page.getByTestId('qa-scope-selector')).toBeVisible();
  await expect(page.getByTestId('qa-scope-select-all')).toHaveCount(0);
  await expect(page.getByTestId('qa-scope-module-all')).toHaveCount(0);
  await expect(page.getByTestId('qa-scope-module-M2')).toHaveAttribute('aria-pressed', 'true');

  // Ask mounted out-of-module question (M6/M7 XRD characterization)
  const chatInput = page.getByTestId('agent-chat-input');
  await chatInput.fill('钢铁的金相与XRD物相表征通常使用什么仪器与检测流程？');
  await page.getByTestId('btn-agent-send').click();
  await expect(page.getByTestId('qa-locked-scope-badge')).toContainText('M2');
  const mountedCard = page.getByTestId('qa-redirect-card').first();
  await expect(mountedCard).toBeVisible({ timeout: 25_000 });
  await expect(mountedCard.getByTestId('qa-redirect-switch-qa')).toBeVisible();

  // Switch to target mounted module QA session (`M7` 认知活动) with prefilled question
  await mountedCard.getByTestId('qa-redirect-switch-qa').click();
  await expect(chatInput).toHaveValue('钢铁的金相与XRD物相表征通常使用什么仪器与检测流程？');
  await expect(page.getByTestId('qa-scope-module-M7')).toHaveAttribute('aria-pressed', 'true');

  // Jump back to steel M2 QA (resumes existing locked M2 session!) and ask unbuilt out-of-module question (M5 creep/service failure)
  await page.getByTestId('nav-panorama').click();
  await page.getByTestId('panorama-card-qa-steel-M2').click();
  await expect(page.getByTestId('qa-locked-scope-badge')).toContainText('M2');
  await chatInput.fill('钢铁在高温高压长期服役工况下的蠕变失效寿命如何演化？');
  await page.getByTestId('btn-agent-send').click();
  await expect(page.getByTestId('qa-redirect-card')).toHaveCount(2, { timeout: 25_000 });
  const unbuiltCard = page.getByTestId('qa-redirect-card').nth(1);
  await expect(unbuiltCard).toBeVisible();
  await expect(unbuiltCard.getByTestId('qa-redirect-goto-builder')).toBeVisible();

  // Verify `在全景图中查看 M5` deep-link highlights M5 in Panorama
  await unbuiltCard.getByTestId('qa-redirect-view-panorama').click();
  await expect(page.getByTestId('nav-panorama')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('panorama-highlight-banner')).toContainText('M5');

  // Return to QA and click `去建 钢铁材料 · M5 服役表现 本体 →` -> Builder prefilled
  await page.getByTestId('nav-chat').click();
  await unbuiltCard.getByTestId('qa-redirect-goto-builder').click();
  await expect(page.getByTestId('builder-target-picker')).toBeVisible();
  await expect(page.getByTestId('builder-module-pill-M5')).toHaveAttribute('aria-pressed', 'true');

  // Mobile 390x844: Panorama SVG visibility, zero overflow, resumed lock & active QA scope switching
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByTestId('nav-panorama').click();
  await expect(page.getByTestId('panorama-mounted-view')).toBeVisible();
  const overflowMounted = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1,
  );
  expect(overflowMounted).toBe(false);
  await page.getByTestId('panorama-view-standards').click();
  await expect(page.getByTestId('panorama-std-svg')).toBeVisible();
  const overflowStd = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1,
  );
  expect(overflowStd).toBe(false);

  // Return to View 1 on 390x844 -> open steel M2 QA (resumes locked session) -> switch to new draft -> test active switching
  await page.getByTestId('panorama-view-mounted').click();
  await expect(page.getByTestId('panorama-card-qa-steel-M2')).toBeVisible();
  await page.getByTestId('panorama-card-qa-steel-M2').click();
  const mobLockedBar = page.getByTestId('qa-scope-locked-bar');
  await expect(mobLockedBar).toBeVisible();
  await expect(mobLockedBar).toContainText('钢铁');
  await expect(mobLockedBar).toContainText('M2');
  await expect(mobLockedBar).toContainText('0.4');

  await page.getByTestId('btn-new-chat-switch-scope').click();
  const mobSelector = page.getByTestId('qa-scope-selector');
  await expect(mobSelector).toBeVisible();
  await expect(page.getByTestId('qa-scope-select-all')).toHaveCount(0);
  await expect(page.getByTestId('qa-scope-module-all')).toHaveCount(0);

  // Actively switch to lfp + M6 and assert radio/module effective state
  await page.getByTestId('qa-scope-option-lfp').click();
  await page.getByTestId('qa-scope-module-M6').click();
  await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('qa-scope-module-M6')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('qa-scope-module-M2')).toHaveAttribute('aria-pressed', 'false');

  // Actively switch back to steel + M2 and assert effective state + boundary summary
  await page.getByTestId('qa-scope-option-steel').click();
  await page.getByTestId('qa-scope-module-M2').click();
  await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByTestId('qa-scope-module-M2')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('qa-scope-module-boundary')).toContainText('已限定：M2 制备与工艺');

  // Send M5 out-of-module question on 390x844 -> assert lock bar + redirect card + zero overflow
  await page.getByTestId('agent-chat-input').fill('钢铁在高温高压长期服役工况下的蠕变失效寿命如何演化？');
  await page.getByTestId('btn-agent-send').click();
  await expect(mobSelector).toBeHidden();
  await expect(mobLockedBar).toBeVisible();
  await expect(mobLockedBar).toContainText('钢铁');
  await expect(mobLockedBar).toContainText('M2');
  await expect(mobLockedBar).toContainText('0.4');
  const mobRedirect = page.getByTestId('qa-redirect-card').first();
  await expect(mobRedirect).toBeVisible({ timeout: 25_000 });
  await expect(mobRedirect).toContainText('M5 服役表现');
  const overflowMobQa = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1,
  );
  expect(overflowMobQa).toBe(false);
}
