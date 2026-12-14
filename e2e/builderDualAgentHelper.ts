import { expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

async function maybeCaptureScreenshot(page: Page, name: string) {
  const dir = process.env.ONTOLOGY_SCREENSHOT_DIR;
  if (!dir) return;
  fs.mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, name), fullPage: false });
}

export async function runDualAgentBuilderE2E(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByTestId('domain-selector').selectOption('lfp');

  // 1. Verify 变更与发版 has ZERO embedded extraction form/tab
  await page.getByTestId('nav-releases').click();
  await expect(page.getByTestId('tab-online-extraction')).toHaveCount(0);
  await expect(page.getByTestId('online-extraction-workspace')).toHaveCount(0);

  const beforeDraftsResp = await page.request.get('/api/v1/domains/lfp/drafts');
  expect(beforeDraftsResp.status()).toBe(200);
  const beforeDraftCount = ((await beforeDraftsResp.json()).drafts ?? []).length;

  // 2. Enter 智能体 -> verify dual-agent switcher -> ask QA & bridge gap to Builder
  await page.getByTestId('nav-chat').click();
  await expect(page.getByTestId('agent-mode-switcher')).toBeVisible();
  await expect(page.getByTestId('agent-switch-qa')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('agent-switch-builder')).toHaveAttribute('aria-pressed', 'false');

  await page.getByTestId('btn-new-session').click();
  await page.getByTestId('agent-chat-input').fill('磷酸铁锂有哪些待补缺口？');
  await page.getByTestId('btn-agent-send').click();
  const bridgeBtn = page.getByTestId('btn-bridge-to-builder').last();
  await expect(bridgeBtn).toBeVisible();
  await bridgeBtn.click();

  await expect(page.getByTestId('ontology-builder-workspace')).toBeVisible();
  await expect(page.getByTestId('agent-switch-builder')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('builder-chat-input')).toHaveValue(/缺口/);

  // 3. Start a clean incremental LFP modeling session & upload local JATS XML into material box
  await page.getByTestId('btn-new-builder-session').click();
  await expect(page.getByTestId('builder-target-picker')).toBeVisible();
  await page.getByTestId('builder-target-domain-select').selectOption('lfp');
  await expect(page.locator('button.btn-primary')).toHaveCount(1);

  const sampleJatsXml = `<?xml version="1.0" encoding="UTF-8"?>
<article>
  <front>
    <article-meta>
      <article-id pub-id-type="doi">10.1000/e2e08-spray-conditioning-2026</article-id>
      <title-group>
        <article-title>Thermal Conditioning and Interfacial Layer Characterization of LFP Precursors</article-title>
      </title-group>
    </article-meta>
  </front>
  <body>
    <sec>
      <title>2.2 Thermal Conditioning Process</title>
      <p>Controlled atmosphere thermal conditioning stabilizes intermediate precursor morphology under dry nitrogen flow prior to final sintering.</p>
      <p>Cross-sectional electron microscopy evaluates interfacial layer uniformity across conditioned cathode powder batches.</p>
    </sec>
  </body>
</article>`;

  await page.getByTestId('builder-upload-input').setInputFiles({
    name: 'e2e08_thermal_conditioning.xml',
    mimeType: 'application/xml',
    buffer: Buffer.from(sampleJatsXml, 'utf-8'),
  });
  await expect(page.getByTestId('builder-upload-notice')).toContainText('已解析入库并挂载到本会话材料箱');
  await expect(page.getByTestId('builder-outcome-canvas')).toBeVisible();
  await expect(page.getByTestId('builder-materials-list')).toContainText(
    'Thermal Conditioning and Interfacial Layer Characterization',
  );

  // 4. Verify slash command hints & `/` autocomplete (`/search`, `/build`, `/refine`, zero `/review`), then run Turn 1
  const slashHints = page.getByTestId('builder-slash-hints');
  await expect(slashHints).toBeVisible();
  await expect(page.getByTestId('btn-slash-cmd-search')).toContainText('/search');
  await expect(page.getByTestId('btn-slash-cmd-build')).toContainText('/build');
  await expect(page.getByTestId('btn-slash-cmd-refine')).toContainText('/refine');
  await expect(slashHints).not.toContainText('/review');

  await page.getByTestId('builder-chat-input').fill('/');
  const slashMenu = page.getByTestId('builder-slash-menu');
  await expect(slashMenu).toBeVisible();
  await expect(slashMenu).toContainText('/search');
  await expect(slashMenu).toContainText('/build');
  await expect(slashMenu).toContainText('/refine');
  await expect(slashMenu).not.toContainText('/review');
  await maybeCaptureScreenshot(page, '01-desktop-1440x900-slash-menu.png');

  await page.getByTestId('slash-menu-option-search').click();
  await expect(page.getByTestId('builder-chat-input')).toHaveValue('/search ');

  await page
    .getByTestId('builder-chat-input')
    .fill('/search 磷酸铁锂前驱体受控热调质工序与界面层表征概念');
  await page.getByTestId('btn-builder-send').click();

  await expect(page.getByTestId('builder-target-locked-bar')).toBeVisible();
  await expect(page.getByTestId('builder-candidate-cards')).toBeVisible();
  await expect(page.getByTestId('builder-candidate-card').first()).toBeVisible();
  await expect(page.getByTestId('btn-confirm-selection-extract')).toBeVisible();
  await expect(page.locator('button.btn-primary')).toHaveCount(1);
  await maybeCaptureScreenshot(page, '02-desktop-1440x900-candidate-selection.png');

  // 5. Turn 2: Click "确认选文并开始建本体" -> drives `/build` -> fast deterministic gate updates Canvas (skipping slow G11!)
  await page.getByTestId('btn-confirm-selection-extract').click();
  await expect(page.getByTestId('builder-tree-summary')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('builder-graph-canvas')).toBeVisible();
  await expect(page.getByTestId('builder-session-status-badge')).toContainText('私有草稿就绪');
  await expect(page.locator('button.btn-primary')).toHaveCount(1);
  await maybeCaptureScreenshot(page, '03-desktop-1440x900-builder-graph-ready.png');

  const midDraftsResp = await page.request.get('/api/v1/domains/lfp/drafts');
  expect(((await midDraftsResp.json()).drafts ?? []).length).toBe(beforeDraftCount);

  await page.getByTestId('builder-tab-terms').click();
  await expect(page.getByTestId('builder-term-selection-summary')).toContainText('已选 4 / 共 4 项');
  await expect(page.getByTestId('builder-g11-summary')).toHaveCount(0);

  // 6a. Turn 3 (Read-only natural chat without `/` command): discusses & asks confirmation WITHOUT mutating draft!
  await page
    .getByTestId('builder-chat-input')
    .fill('我想补充一个表征受控热调质气氛控制制度的数据属性，你看怎么加合适？');
  await page.getByTestId('btn-builder-send').click();
  await expect(page.getByTestId('builder-msg-assistant').last()).toContainText('按这个改吗');
  await expect(page.getByTestId('builder-term-selection-summary')).toContainText('已选 4 / 共 4 项');

  // 6b. Turn 4 (User confirms / `/refine`): modifies `draft.json` in place & updates Canvas to 5 terms!
  await page.getByTestId('builder-chat-input').fill('好，按你刚说的改');
  await page.getByTestId('btn-builder-send').click();

  await expect(page.getByTestId('builder-term-selection-summary')).toContainText(
    '已选 5 / 共 5 项',
    { timeout: 20_000 },
  );
  await expect(page.getByTestId('builder-gate-summary')).toContainText('门禁通过');
  await expect(page.getByTestId('btn-builder-terms-mode-layered')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await maybeCaptureScreenshot(page, '04-desktop-1440x900-layered-review-after-refine.png');

  await page.getByTestId('btn-builder-terms-mode-flat').click();
  await expect(page.getByTestId('btn-builder-terms-mode-flat')).toHaveAttribute(
    'aria-pressed',
    'true',
  );

  // Click verbatim quote inside Canvas -> slides out LiteratureReaderDrawer with highlighted paragraph!
  const stageChk = page
    .locator('[data-testid^="chk-builder-term-ThermalConditioningStage"]')
    .first();
  const stepChk = page
    .locator('[data-testid^="chk-builder-term-ControlledAtmosphereStep"]')
    .first();
  const stageCode = ((await stageChk.getAttribute('data-testid')) || '').replace(
    'chk-builder-term-',
    '',
  );
  const stepCode = ((await stepChk.getAttribute('data-testid')) || '').replace(
    'chk-builder-term-',
    '',
  );
  expect(stageCode.length).toBeGreaterThan(5);
  expect(stepCode.length).toBeGreaterThan(5);

  await page.getByTestId(`btn-builder-quote-${stageCode}`).click();
  const litDrawer = page.getByTestId('literature-reader-drawer');
  await expect(litDrawer).toBeVisible();
  await expect(litDrawer).toContainText('Thermal Conditioning');
  await litDrawer.getByTestId('btn-close-lit-drawer').click();
  await expect(litDrawer).toBeHidden();

  // Zero horizontal overflow across 1440 / 768 / 390 on Dual-Agent Builder + Canvas + capture mobile 390x844
  for (const [w, h] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width: w, height: h });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected no horizontal overflow in ontology builder at ${w}px`).toBe(false);
    if (w === 390) {
      await maybeCaptureScreenshot(page, '05-mobile-390x844-builder-workspace.png');
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });

  // 7. Uncheck depended-on parent `stageCode` & click "提交为待审草稿" -> verify 422 dangling block!
  await stageChk.uncheck();
  await expect(page.getByTestId('builder-term-selection-summary')).toContainText('已选 4 / 共 5 项');
  await page.getByTestId('btn-submit-session-draft').click();
  const submitConflict = page.getByTestId('builder-submit-conflict-banner');
  await expect(submitConflict).toBeVisible();
  await expect(submitConflict).toContainText(stepCode);

  // Re-check parent `stageCode`, exclude leaf `stepCode`, and submit for audit!
  await stageChk.check();
  await stepChk.uncheck();
  await expect(page.getByTestId('builder-term-selection-summary')).toContainText('已选 4 / 共 5 项');
  await page.getByTestId('btn-submit-session-draft').click();
  const gotoDraftBtn = page.getByTestId('btn-goto-submitted-draft');
  await expect(gotoDraftBtn).toBeVisible();
  await expect(page.getByTestId('builder-g11-summary')).toContainText('ontology-auto-review-v1');

  // 8. Jump to 变更与发版 -> verify bidirectional link "回到原建本体对话" & approve release!
  await gotoDraftBtn.click();
  await expect(page.getByTestId('nav-releases')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('structural-gate-report')).toContainText('门禁通过');
  const backToBuilderBtn = page.getByTestId('btn-back-to-builder-session');
  await expect(backToBuilderBtn).toBeVisible();

  await backToBuilderBtn.click();
  await expect(page.getByTestId('ontology-builder-workspace')).toBeVisible();
  await page.getByTestId('btn-goto-submitted-draft').click();

  await page
    .getByTestId('review-comment-input')
    .fill('核对多轮建本体智能体提交草稿：已剔除细粒度子段，批准发版');
  await page.getByTestId('release-version-input').fill('1.0.0+import.15');
  await page.getByTestId('btn-approve-release').click();

  await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.15');
  await expect(page.getByTestId('git-release-timeline')).toContainText('lfp/1.0.0+import.15');

  await page.getByTestId('nav-atlas').click();
  await page.getByTestId('atlas-search-input').fill(stageCode);
  await expect(page.getByTestId('atlas-tree')).toContainText('受控热调质工序');
  await page.getByTestId('atlas-search-input').fill(stepCode);
  await expect(page.getByTestId('atlas-tree')).not.toContainText('惰性气氛恒温段');
  await page.getByTestId('atlas-search-input').fill('');
}
