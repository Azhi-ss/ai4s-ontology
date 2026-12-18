import { expect, test, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { runAtlasFullOverviewAndFocusE2E } from './atlasOverviewHelper';
import { runDualAgentBuilderE2E } from './builderDualAgentHelper';
import { runBuilderLayeredReviewAndGraphModalE2E } from './builderLayeredReviewHelper';
import { runEvidenceQuoteKindAndG09E2E, runLiteratureCitationDrawerE2E } from './evidenceAndLiteratureHelper';
import { runPureKnowledgeQaWebSearchAndMultiPageE2E } from './qaPureKnowledgeAndWebSearchHelper';
import { runSplitResearchCanvasVariantBE2E } from './qaSplitResearchCanvasHelper';
import { runReleaseAndGateWorkflowE2E } from './releaseWorkflowHelper';
import { runConcurrentIsolatedSessionsE2E } from './concurrentSessionsHelper';

const MATERIALS_DIR =
  process.env.ONTOLOGY_MATERIALS_DIR || '/Users/dp/.orca/bots/ontology-workbench/materials';
const E2E_DATA_DIR =
  process.env.ONTOLOGY_E2E_DATA_DIR || '/tmp/ontology-workbench-e2e-data';

async function assertZeroOverflowAllTabs(page: Page, width: number, height: number) {
  await page.setViewportSize({ width, height });
  for (const tabTestId of ['nav-panorama', 'nav-atlas', 'nav-chat', 'nav-releases']) {
    await page.getByTestId(tabTestId).click();
    await expect(page.getByTestId(tabTestId)).toHaveAttribute('aria-current', 'page');
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected no horizontal overflow at ${width}px on ${tabTestId}`).toBe(
      false,
    );
  }
}

test.describe.serial('Ontology Workbench End-to-End Verification (E2E-01 to E2E-06)', () => {
  test('E2E-01: Three domains load, UI-SPEC v1 theme active, legacy HTML removed & 1440/768/390 zero overflow', async ({
    page,
    request,
  }) => {
    await page.goto('/');
    await expect(page.getByTestId('nav-panorama')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('button', { name: '成熟度' })).toHaveCount(0);
    await expect(page.getByTestId('nav-chat')).toHaveText('智能体');
    await expect(page.getByTestId('panorama-title')).toHaveText('AI4S 全景本体');
    await page.getByTestId('nav-atlas').click();

    // Domain & version switching via top-bar dropdowns (UI-SPEC v1 §5)
    const domainSelect = page.getByTestId('domain-selector');
    await expect(domainSelect).toBeVisible();

    await domainSelect.selectOption('steel');
    await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
    await expect(page.getByTestId('atlas-tree')).toBeVisible();
    await expect(page.getByTestId('atlas-orthogonal-tree-view')).toBeVisible();
    await page.getByTestId('btn-atlas-mode-full').click();
    await expect(page.getByTestId('atlas-echarts-canvas').locator('canvas').first()).toBeVisible();
    await page.getByTestId('btn-atlas-lens-tree').click();

    await domainSelect.selectOption('alu');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.15');
    await expect(page.getByTestId('atlas-tree')).toContainText('制造对象');

    await domainSelect.selectOption('lfp');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // Verify unified Scholarly Atlas theme (#f4f1ea warm paper + #296b68 celadon accent) & unified sans-serif typography
    await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(244, 241, 234)');
    await expect(page.locator('body')).toHaveCSS('color', 'rgb(38, 59, 58)');
    await expect(page.getByTestId('nav-atlas')).toHaveCSS(
      'border-bottom-color',
      'rgb(41, 107, 104)',
    );
    await expect(page.getByTestId('nav-atlas')).toHaveCSS('color', 'rgb(41, 107, 104)');
    const fontCheck = await page.evaluate(() => {
      const h1 = document.querySelector('.brand-title');
      const body = document.body;
      return {
        bodyFont: window.getComputedStyle(body).fontFamily,
        titleFont: h1 ? window.getComputedStyle(h1).fontFamily : '',
        primaryCount: document.querySelectorAll('button.btn-primary').length,
      };
    });
    expect(fontCheck.titleFont).not.toMatch(/songti|georgia|ui-rounded/i);
    expect(fontCheck.primaryCount).toBeLessThanOrEqual(1);

    // On-demand graph labels switch in Entity Type overview lens
    await page.getByTestId('btn-atlas-mode-full').click();
    const labelsToggle = page.getByTestId('toggle-show-all-labels');
    await expect(labelsToggle).not.toBeChecked();
    await labelsToggle.check();
    await expect(labelsToggle).toBeChecked();
    await labelsToggle.uncheck();

    // Search & click node with real evidence quotes (喷雾干燥 E28ec1092f3)
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('喷雾干燥');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('E28ec1092f3');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('原文引句');
    await page.getByTestId('atlas-search-input').fill('');

    // Open domain-rules right drawer from Atlas toolbar
    await page.getByTestId('btn-domain-rules').click();
    const rulesDrawer = page.getByTestId('rules-drawer');
    await expect(rulesDrawer).toBeVisible();
    await expect(rulesDrawer).toContainText('磷酸铁锂');
    await rulesDrawer.getByRole('button', { name: '关闭' }).click();
    await expect(rulesDrawer).toBeHidden();

    // Verify legacy static HTML exhibit link & route removed, data-repo copies absent, materials/ SHA-256 intact
    await expect(page.getByTestId('link-original-html')).toHaveCount(0);
    for (const domainId of ['steel', 'alu', 'lfp']) {
      const removedResp = await request.get(`/api/v1/domains/${domainId}/original-html`);
      expect(removedResp.status()).toBe(404);
      expect(
        fs.existsSync(path.join(E2E_DATA_DIR, 'domains', domainId, 'exhibits-original')),
      ).toBe(false);
    }
    execFileSync('shasum', ['-a', '256', '-c', 'MANIFEST.sha256'], {
      cwd: MATERIALS_DIR,
      stdio: 'ignore',
    });

    // Zero page-level horizontal overflow at 1440px, 768px, and 390px across all 4 pages
    await assertZeroOverflowAllTabs(page, 1440, 900);
    await assertZeroOverflowAllTabs(page, 768, 1024);
    await assertZeroOverflowAllTabs(page, 390, 844);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId('nav-atlas').click();
  });

  test('E2E-02: AI4S Panorama two-tier state machine (6 empty layers -> in-place expand without pan/zoom -> 4-section inspector -> linked close -> Pure L0 reset -> full panorama & clean exit)', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');
    await expect(page.getByTestId('nav-panorama')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('button', { name: '成熟度' })).toHaveCount(0);
    await expect(page.getByTestId('panorama-title')).toHaveText('AI4S 全景本体');

    const canvas = page.getByTestId('panorama-canvas');
    await expect(canvas).toBeVisible();
    await expect(canvas).toHaveAttribute('data-ready', '1');

    const stageBg = await page.locator('.panorama-stage-wrap').evaluate((el) => {
      return getComputedStyle(el).backgroundColor;
    });
    expect(stageBg).toBe('rgb(255, 253, 247)');

    const clickWorld = async (wx: number, wy: number) => {
      await page.evaluate(
        () => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))),
      );
      const camRaw = (await canvas.getAttribute('data-camera')) ?? '0,0,1';
      const [cx, cy, scale] = camRaw.split(',').map(Number);
      await canvas.click({
        position: { x: cx + wx * scale, y: cy + wy * scale },
      });
    };

    // 1. Default first frame: Layered tier with 6 empty short-title blocks & ONLY 2 switches
    await expect(canvas).toHaveAttribute('data-tier', 'layered');
    await expect(canvas).toHaveAttribute('data-visible-zones', 'M1,M2,M3,M4,M5,L05');
    await expect(canvas).toHaveAttribute('data-expanded-zones', '');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '0');

    await expect(page.getByTestId('panorama-controls').locator('button')).toHaveCount(2);
    await expect(page.getByTestId('panorama-scope-l0')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-toggle-full')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-count')).toHaveCount(0);
    await expect(page.getByTestId('panorama-legend')).toHaveCount(0);
    await expect(page.getByTestId('panorama-zoom-controls')).toHaveCount(0);
    await expect(page.getByTestId('panorama-toggle-pssp')).toHaveCount(0);
    await expect(page.getByTestId('panorama-toggle-firewall')).toHaveCount(0);
    await expect(page.getByTestId('panorama-caseA')).toHaveCount(0);
    await expect(page.getByTestId('panorama-reset-view')).toHaveCount(0);
    await expect(page.getByTestId('panorama-inspector')).toHaveCount(0);

    const painted = await canvas.evaluate((node) => {
      const canvasEl = node as HTMLCanvasElement;
      const ctx = canvasEl.getContext('2d');
      if (!ctx || canvasEl.width < 10 || canvasEl.height < 10) return 0;
      const { data } = ctx.getImageData(0, 0, canvasEl.width, canvasEl.height);
      let ink = 0;
      for (let i = 0; i < data.length; i += 64) {
        const r = data[i] ?? 0;
        const g = data[i + 1] ?? 0;
        const b = data[i + 2] ?? 0;
        const a = data[i + 3] ?? 0;
        const paper = a > 0 && r > 248 && g > 246 && b > 240;
        if (a > 20 && !paper) ink += 1;
      }
      return ink;
    });
    expect(painted).toBeGreaterThan(25);

    // 2. Click M1 layer title/blank area -> expands M1 in-place with ZERO zoom or pan
    const cameraBefore = await canvas.getAttribute('data-camera');
    expect(cameraBefore).toBeTruthy();

    await clickWorld(120, 180); // M1 header/blank area
    await expect(canvas).toHaveAttribute('data-expanded-zones', 'M1');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '6');
    await expect(canvas).toHaveAttribute('data-camera', cameraBefore!);
    await expect(page.getByTestId('panorama-inspector')).toHaveCount(0);

    // Wheel event on canvas in layered tier must NOT zoom
    await canvas.hover({ position: { x: 200, y: 200 } });
    await page.mouse.wheel(0, -240);
    await expect(canvas).toHaveAttribute('data-camera', cameraBefore!);

    // 3. Click class card `制备与加工执行` (ProcessExecution: x=140, y=260) -> opens 4-section inspector
    await clickWorld(140, 260);
    const inspector = page.getByTestId('panorama-inspector');
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('制备与加工执行');
    await expect(page.getByTestId('panorama-field-def')).toContainText('形式定义');
    await expect(page.getByTestId('panorama-field-def')).toContainText('物理化学发生体');
    await expect(page.getByTestId('panorama-field-ext')).toContainText('外部标准对齐');
    await expect(page.getByTestId('panorama-field-ext')).toContainText('BFO 2020:Process');
    await expect(page.getByTestId('panorama-field-int')).toContainText('内部三域映射');
    await expect(page.getByTestId('panorama-field-int')).toContainText('ProcessExecution');
    await expect(page.getByTestId('panorama-field-boundary')).toContainText('防幻觉边界');
    await expect(page.getByTestId('panorama-field-boundary')).toContainText('PlanAndProtocol');
    await expect(canvas).toHaveAttribute('data-expanded-zones', 'M1');

    // 4. Expand M2, collapse M2 (only M2 collapses, M1 & inspector stay open), then collapse M1 -> inspector closes!
    await clickWorld(520, 180); // M2 header/blank area
    await expect(canvas).toHaveAttribute('data-expanded-zones', 'M1,M2');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '15');

    await clickWorld(520, 180); // Collapse M2 only
    await expect(canvas).toHaveAttribute('data-expanded-zones', 'M1');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '6');
    await expect(inspector).toBeVisible();

    await clickWorld(120, 180); // Collapse M1 (hosts selected node) -> linked close!
    await expect(canvas).toHaveAttribute('data-expanded-zones', '');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '0');
    await expect(inspector).toHaveCount(0);
    await expect(canvas).toHaveAttribute('data-camera', cameraBefore!);

    // 5. Expand L0.5 & open L0.5 class inspector -> toggle `仅 Pure L0` ON & OFF -> L0.5 returns as empty title block
    await clickWorld(120, 910); // L0.5 header/blank area
    await expect(canvas).toHaveAttribute('data-expanded-zones', 'L05');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '8');
    await clickWorld(250, 964); // MaterialBatch (`材料批次与谱系`)
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('材料批次与谱系');

    await page.getByTestId('panorama-scope-l0').click();
    await expect(page.getByTestId('panorama-scope-l0')).toHaveAttribute('aria-pressed', 'true');
    await expect(canvas).toHaveAttribute('data-visible-zones', 'M1,M2,M3,M4,M5');
    await expect(inspector).toHaveCount(0);
    await expect(canvas).toHaveAttribute('data-camera', cameraBefore!);

    await page.getByTestId('panorama-scope-l0').click();
    await expect(page.getByTestId('panorama-scope-l0')).toHaveAttribute('aria-pressed', 'false');
    await expect(canvas).toHaveAttribute('data-visible-zones', 'M1,M2,M3,M4,M5,L05');
    await expect(canvas).toHaveAttribute('data-expanded-zones', '');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '0');

    // 6. Carry `仅 Pure L0` into `完整全景` -> verify PSSP=on, Firewall=off, Case=none, non-collapsible layers
    await clickWorld(120, 180); // Expand M1 before entering full panorama
    await expect(canvas).toHaveAttribute('data-expanded-zones', 'M1');
    await page.getByTestId('panorama-scope-l0').click();
    await expect(page.getByTestId('panorama-scope-l0')).toHaveAttribute('aria-pressed', 'true');

    await page.getByTestId('panorama-toggle-full').click();
    await expect(canvas).toHaveAttribute('data-tier', 'full');
    await expect(page.getByTestId('panorama-toggle-full')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('panorama-scope-l0')).toHaveAttribute('aria-pressed', 'true');
    await expect(canvas).toHaveAttribute('data-visible-zones', 'CAP,M1,M2,M3,M4,M5');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '32'); // 29 Pure L0 + 3 CAP plugs
    await expect(page.getByTestId('panorama-count')).toContainText('29');
    await expect(page.getByTestId('panorama-legend')).toBeVisible();
    await expect(page.getByTestId('panorama-zoom-controls')).toBeVisible();
    await expect(page.getByTestId('panorama-reset-view')).toBeVisible();

    await expect(page.getByTestId('panorama-toggle-pssp')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('panorama-toggle-firewall')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-caseA')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-caseB')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-caseC')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-case-banner')).toHaveCount(0);

    // Clicking M1 layer header/blank area in full panorama MUST NOT collapse M1
    await clickWorld(120, 180);
    await expect(canvas).toHaveAttribute('data-visible-node-count', '32');

    // Zoom & node inspector work in full panorama
    const zoom = page.getByTestId('panorama-zoom');
    const zoomBefore = ((await zoom.textContent()) ?? '').trim();
    await page.getByTestId('panorama-zoom-in').click();
    await expect(zoom).not.toHaveText(zoomBefore);
    await page.getByTestId('panorama-reset-view').click();

    await page.getByTestId('panorama-caseB').click();
    await expect(page.getByTestId('panorama-case-banner')).toBeVisible();

    await clickWorld(550, 260); // MaterialEntity (`材料实体`)
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('材料实体');

    // 7. Press `完整全景` again -> exit to empty short-title blocks, collapse all layers & close inspector
    await page.getByTestId('panorama-toggle-full').click();
    await expect(canvas).toHaveAttribute('data-tier', 'layered');
    await expect(page.getByTestId('panorama-toggle-full')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('panorama-scope-l0')).toHaveAttribute('aria-pressed', 'true');
    await expect(canvas).toHaveAttribute('data-visible-zones', 'M1,M2,M3,M4,M5');
    await expect(canvas).toHaveAttribute('data-expanded-zones', '');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '0');
    await expect(inspector).toHaveCount(0);
    await expect(page.getByTestId('panorama-count')).toHaveCount(0);
    await expect(page.getByTestId('panorama-legend')).toHaveCount(0);
    await expect(page.getByTestId('panorama-zoom-controls')).toHaveCount(0);

    // Uncheck `仅 Pure L0` -> back to 6 empty blocks
    await page.getByTestId('panorama-scope-l0').click();
    await expect(canvas).toHaveAttribute('data-visible-zones', 'M1,M2,M3,M4,M5,L05');
    await expect(canvas).toHaveAttribute('data-visible-node-count', '0');

    // Mobile 390x844 zero horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    expect(overflow).toBe(false);
  });

  test('E2E-03: De-inflated gap counts on Steel & LFP, drawer category breakdown & proposal creation', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('nav-atlas').click();

    // Steel 0.4: 425 all-candidate entries collapse into 1 domain-level actionable gap (not 473)
    await page.getByTestId('domain-selector').selectOption('steel');
    await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
    await expect(page.getByTestId('gap-actionable-badge')).toHaveText('1');

    await page.getByTestId('btn-gap-drawer').click();
    const steelGapDrawer = page.getByTestId('gap-drawer');
    await expect(steelGapDrawer).toBeVisible();
    await expect(steelGapDrawer).toContainText('全域未经专家审定');
    await expect(steelGapDrawer).toContainText('等待 04/05 参考资料包');
    await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText('1');
    await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText('0');
    await steelGapDrawer.getByRole('button', { name: '关闭' }).click();

    // LFP 1.0.0+import.13: 14 actionable gaps (8 pending_expert_review + 6 historical),
    // while 34 in_graph_missing_anchor and 6 missing_source_file are counted separately (never mixed)
    await page.getByTestId('domain-selector').selectOption('lfp');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');
    await expect(page.getByTestId('gap-actionable-badge')).toHaveText('14');

    await page.getByTestId('btn-gap-drawer').click();
    const gapDrawer = page.getByTestId('gap-drawer');
    await expect(gapDrawer).toBeVisible();
    await expect(page.getByTestId('gap-split-summary')).toContainText(
      '待专家审定 8 条 · 已入图，缺证据锚点 34 条',
    );

    // Verify split factual gap categories display separate non-overlapping counts
    await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText('8');
    await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText('34');
    await expect(page.getByTestId('gap-filter-historical_unconfirmed')).toContainText('6');
    await expect(page.getByTestId('gap-filter-missing_source_file')).toContainText('6');

    await page.getByTestId('gap-filter-pending_expert_review').click();
    await expect(gapDrawer).toContainText('pending_expert_review');

    await page.getByTestId('gap-filter-in_graph_missing_anchor').click();
    await expect(gapDrawer).toContainText('in_graph_missing_anchor');

    await page.getByTestId('gap-filter-missing_source_file').click();
    await expect(gapDrawer).toContainText('missing_source_file');

    await page.getByTestId('gap-filter-historical_unconfirmed').click();
    await expect(gapDrawer).toContainText('historical_unconfirmed');

    // Convert a gap into a ChangeProposal
    await page.getByTestId('btn-gap-to-proposal').first().click();
    const propForm = page.getByRole('dialog', { name: '发起变更提案' });
    await expect(propForm).toBeVisible();
    await page.getByTestId('proposal-title-input').fill('补全 LFP 历史审计待核实条目');
    await page.getByTestId('proposal-rationale-input').fill('依据工艺规范补全待确认SOP与字段约束');
    await page.getByTestId('btn-submit-proposal').click();
    await expect(propForm).toBeHidden();

    // Create a proposal directly from an Atlas node
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();
    await page.getByTestId('btn-propose-from-node').click();
    const nodePropForm = page.getByRole('dialog', { name: '发起变更提案' });
    await page.getByTestId('proposal-title-input').fill('细化喷雾干燥热风温度参数绑定');
    await page.getByTestId('proposal-rationale-input').fill('关联实测热风进出口温度字段');
    await page.getByTestId('btn-submit-proposal').click();
    await expect(nodePropForm).toBeHidden();

    // Proposals appear in merged 变更与发版 pending queue
    await page.getByTestId('nav-releases').click();
    const propList = page.getByTestId('proposal-list');
    await expect(propList).toContainText('补全 LFP 历史审计待核实条目');
    await expect(propList).toContainText('细化喷雾干燥热风温度参数绑定');
  });

  test('E2E-04: LFP V0.1 demo in releases, Primary Chat Markdown + XSS protection + Seatbelt sandbox + Locate', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('domain-selector').selectOption('lfp');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // Verify LFP V0.1 demo topic is integrated inside 变更与发版 queue
    await page.getByTestId('nav-releases').click();
    const demoBanner = page.getByTestId('lfp-demo-banner');
    await expect(demoBanner).toBeVisible();
    await expect(demoBanner).toContainText('V0.1');
    await expect(demoBanner).toContainText('draft_for_audit');
    await expect(demoBanner).toContainText('现成资产展示');
    await expect(demoBanner).toContainText('10.3390/esa3030014');

    // Jump from Atlas node -> "就该节点提问" -> nav-chat
    await page.getByTestId('nav-atlas').click();
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();
    await page.getByTestId('btn-ask-from-node').click();

    await expect(page.getByTestId('nav-chat')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('agent-sandbox-status')).toContainText('沙箱已启用');
    await expect(page.getByTestId('agent-sandbox-status')).toContainText(/seatbelt/i);
    await expect(page.getByTestId('chat-session-sidebar')).toBeVisible();
    await expect(page.getByTestId('qa-home-host')).toBeVisible();
    await expect(page.getByTestId('qa-research-canvas')).toHaveCount(0);
    await expect(page.getByTestId('agent-chat-input')).toHaveValue(/喷雾干燥/);
    await expect(page.locator('button.btn-primary')).toHaveCount(1);

    // Verify left session sidebar is collapsible
    await page.getByTestId('btn-toggle-session-col').click();
    await expect(page.getByTestId('chat-session-sidebar')).toBeHidden();
    await page.getByTestId('btn-toggle-session-col').click();
    await expect(page.getByTestId('chat-session-sidebar')).toBeVisible();

    // Turn 1: Real sandboxed bash fallback multi-hop path query
    await page
      .getByTestId('agent-chat-input')
      .fill('喷雾干燥到水分测定有哪些允许关系路径？引用了哪些论文依据？');
    await page.getByTestId('btn-agent-send').click();

    await expect(page.getByTestId('agent-msg-user').first()).toContainText('喷雾干燥到水分测定');
    const trace = page.getByTestId('agent-tool-trace').first();
    await expect(trace).toBeVisible();
    // Tool trace collapsed by default per UI-SPEC §6.2
    await expect(trace).not.toHaveAttribute('open', '');
    await trace.locator('summary').click();
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText(
      'workbench.cli query',
    );
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText('exit 0');
    await expect(page.getByTestId('agent-answer-body').first()).toContainText('喷雾干燥');
    await expect(page.getByTestId('agent-answer-body').first()).not.toContainText('E28ec1092f3');
    // Markdown <strong> rendered properly instead of literal **
    await expect(page.getByTestId('agent-answer-body').first().locator('strong').first()).toBeVisible();
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('tokens');
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('bash');
    await expect(page.getByTestId('chat-evidence-sidebar')).toContainText('馆藏文献');

    // Return to clean session, verify streaming Markdown + XSS defense + clickable [1] citation ref & legacy chip compat
    await page.getByTestId('btn-new-session').click();
    await expect(page.getByTestId('agent-message-list')).not.toContainText('喷雾干燥到水分测定');

    // Route mock SSE stream containing multi-chunk Markdown + XSS payloads
    const streamedMarkdown = [
      '### 喷雾干燥工艺要点\n\n',
      '- 核心步骤：**喷雾干燥** 原文出处 [1]，兼容历史角标 [E28ec1092f3 @ 1.0.0+import.13 | LFPP_6326ba4a7a/10.1038/s41598-025-99729-8]\n',
      '- 入口温度：`sprayInletTemperature` [示例](javascript:alert(9)) [参考](https://example.org/doc)\n\n',
      '> 原文引句：the slurry was spray dried to obtain the precursor\n\n',
      '```json\n{"step": "spray_dry"}\n```\n\n',
      '<img src=x onerror="window.__xss_fired=true"><script>window.__xss_script=true</script>',
    ];

    await page.route('**/api/v1/agent/chat', async (route) => {
      const sseBody = [
        `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-md-sess', scopes: [{ domain_id: 'lfp', version: '1.0.0+import.13' }], scope_locked: true, model: 'mock-md' })}\n\n`,
        `event: tool_start\ndata: ${JSON.stringify({ id: 'mock-tc-1', tool: 'bash', command: 'rg -n "spray dried" parsed/*.md', description: '查询喷雾干燥的概念定义与文献样例' })}\n\n`,
        `event: tool_end\ndata: ${JSON.stringify({ id: 'mock-tc-1', tool: 'bash', command: 'rg -n "spray dried" parsed/*.md', description: '查询喷雾干燥的概念定义与文献样例', exit_code: 0, output: 'hit', truncated: false, duration_ms: 12 })}\n\n`,
        ...streamedMarkdown.map((chunk) => `event: delta\ndata: ${JSON.stringify({ text: chunk })}\n\n`),
        `event: citations\ndata: ${JSON.stringify({ citations: [{ ref: 1, source_type: 'library', citation_type: 'literature', code: 'E28ec1092f3', name: 'Effect of impurities in FePO4 raw materials', title: 'Effect of impurities in FePO4 raw materials', domain_id: 'lfp', version: '1.0.0+import.13', source_id: 'LFPP_6326ba4a7a', canonical_source_id: 'LFPP_6326ba4a7a', doi: '10.1038/s41598-025-99729-8', location: 'LFP preparation ¶1', quote: 'the slurry was spray dried to obtain the precursor', quote_kind: 'verbatim_quote', has_pdf: true, has_parsed_text: true }, { code: 'E3792dae1dc', name: '工艺执行', domain_id: 'lfp', version: '1.0.0+import.13', source_id: 'S0', source_note: 'S0' }], draft_files: [] })}\n\n`,
        `event: metrics\ndata: ${JSON.stringify({ tokens_in: 120, tokens_out: 80, context_used_pct: 1.2, context_window: 128000, elapsed_sec: 0.4, bash_calls: 1, estimated_cost_usd: 0.0001 })}\n\n`,
        `event: done\ndata: ${JSON.stringify({ session_id: 'mock-md-sess', scopes: [{ domain_id: 'lfp', version: '1.0.0+import.13' }], scope_locked: true, mode: 'online_freehand_bash', refused: false, model: 'mock-md' })}\n\n`,
      ].join('');
      await route.fulfill({
        status: 200,
        contentType: 'text/event-stream; charset=utf-8',
        body: sseBody,
      });
    });

    await page.getByTestId('agent-chat-input').fill('测试流式 Markdown 与 XSS');
    await page.getByTestId('btn-agent-send').click();

    // Verify tool_start.description rendered in tool trace & placeholder S0 hidden in citation sidebar
    const mockTrace = page.getByTestId('agent-tool-trace').last();
    await expect(mockTrace).toContainText('查询喷雾干燥的概念定义与文献样例');
    await expect(page.getByTestId('chat-evidence-sidebar')).not.toContainText('来源：S0');

    const mdBody = page.getByTestId('agent-answer-body').last();
    await expect(mdBody.locator('h4')).toContainText('喷雾干燥工艺要点');
    await expect(mdBody.locator('ul li')).toHaveCount(2);
    await expect(mdBody.locator('strong')).toContainText('喷雾干燥');
    await expect(mdBody.locator('code.md-inline-code')).toContainText('sprayInletTemperature');
    await expect(mdBody.locator('blockquote')).toContainText('the slurry was spray dried');
    await expect(mdBody.locator('pre.md-code-block')).toContainText('"step": "spray_dry"');
    // Only safe https link rendered as <a>, javascript: link stayed text
    await expect(mdBody.locator('a')).toHaveCount(1);
    await expect(mdBody.locator('a')).toHaveAttribute('href', 'https://example.org/doc');
    // Zero raw <img> or <script> tags executed
    await expect(mdBody.locator('img')).toHaveCount(0);
    await expect(mdBody.locator('script')).toHaveCount(0);
    const xssFired = await page.evaluate(() => ({
      img: (window as unknown as { __xss_fired?: boolean }).__xss_fired,
      scr: (window as unknown as { __xss_script?: boolean }).__xss_script,
    }));
    expect(xssFired.img).toBeUndefined();
    expect(xssFired.scr).toBeUndefined();

    // Clicking rendered [E28ec1092f3 @ 1.0.0+import.13 | ...] chip navigates to Atlas
    await mdBody.getByTestId('agent-concept-chip-E28ec1092f3').last().click();
    await expect(page.getByTestId('nav-atlas')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('喷雾干燥');

    // Unroute mock & verify strict refusal against real backend
    await page.unroute('**/api/v1/agent/chat');
    await page.getByTestId('nav-chat').click();
    await page.getByTestId('btn-new-session').click();
    await page.getByTestId('agent-chat-input').fill('暗物质超光速反应釜参数是什么？');
    await page.getByTestId('btn-agent-send').click();
    await expect(page.getByTestId('agent-msg-assistant').last()).toContainText('拒答');
  });

  test('E2E-04B: Explicit multi-graph scope selector, session-level locking, cross-graph sessions & cross-graph locate', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('domain-selector').selectOption('lfp');
    await page.getByTestId('nav-chat').click();

    // 1. Existing LFP sessions from E2E-04 remain visible even after switching global top-bar domain to steel/alu
    const sessionList = page.getByTestId('chat-session-list');
    await expect(sessionList).toContainText('喷雾干燥到水分测定');
    const initialSessionCount = await sessionList.locator('.chat-session-item').count();
    expect(initialSessionCount).toBeGreaterThanOrEqual(1);

    await page.getByTestId('domain-selector').selectOption('steel');
    await expect(sessionList).toContainText('喷雾干燥到水分测定');

    // 2. Repeated clicks on "新建对话" enter clean unlocked draft without creating duplicate empty sessions
    await page.getByTestId('btn-new-session').click();
    await page.getByTestId('btn-new-session').click();
    await expect(sessionList.locator('.chat-session-item')).toHaveCount(initialSessionCount);

    // 3. Explicit scope selector visible with per-domain toggle + version select + zero-selection guard
    const scopeSelector = page.getByTestId('qa-scope-selector');
    await expect(scopeSelector).toBeVisible();
    await expect(scopeSelector).toContainText('选择领域知识库范围');
    await expect(scopeSelector).toContainText('发送首问后锁定领域范围');
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-version-steel')).toHaveValue('0.4');
    await expect(page.getByTestId('qa-scope-version-lfp')).toHaveValue('1.0.0+import.13');

    // Verify starter prompt cards contain authentic domain QA examples and zero dev/governance jargon
    const starterBtns = page.getByTestId('agent-starter-prompt');
    await expect(starterBtns).toHaveCount(3);
    await expect(page.locator('main')).not.toContainText('domain-rules.txt');
    await expect(page.locator('main')).not.toContainText('四环节成熟度');
    await expect(page.getByTestId('agent-message-list')).not.toContainText('允许关系路径');

    // Unchecking the only selected graph disables send and displays lightweight hint
    await page.getByTestId('qa-scope-option-steel').click();
    await expect(page.getByTestId('qa-scope-empty-hint')).toContainText('请至少选择一个领域知识库');
    await page.getByTestId('agent-chat-input').fill('对比 材料批次 与 喷雾干燥 的定义与文献依据');
    await expect(page.getByTestId('btn-agent-send')).toBeDisabled();

    // Select all published graphs, then uncheck alu -> steel + lfp multi-graph selection
    await page.getByTestId('qa-scope-select-all').click();
    await expect(page.getByTestId('qa-scope-select-all')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-alu')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'true');
    await expect(starterBtns).toHaveCount(3);
    await expect(starterBtns.first()).toContainText('对比钢铁、铝合金、磷酸铁锂（LFP）');
    await expect(page.locator('main')).not.toContainText('domain-rules.txt');
    await expect(page.locator('main')).not.toContainText('四环节成熟度');

    await page.getByTestId('qa-scope-option-alu').click();
    await expect(page.getByTestId('qa-scope-option-alu')).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('btn-agent-send')).toBeEnabled();

    // Zero overflow on unlocked scope selector across 1440 / 768 / 390 viewports
    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      );
      expect(overflow, `Expected no overflow in unlocked scope selector at ${w}px`).toBe(false);
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // 4. Send first multi-graph question -> immediately locks scope & switches to read-only locked bar
    await page.getByTestId('btn-agent-send').click();
    await expect(page.getByTestId('qa-scope-selector')).toBeHidden();
    const lockedBar = page.getByTestId('qa-scope-locked-bar');
    await expect(lockedBar).toBeVisible();
    await expect(lockedBar).toContainText('已锁定知识库');
    await expect(lockedBar).toContainText('0.4');
    await expect(lockedBar).toContainText('1.0.0+import.13');
    await expect(page.getByTestId('btn-new-chat-switch-scope')).toBeVisible();

    // Verify multi-graph literature citations from BOTH steel and lfp (and zero S0 placeholders)
    const citationsCol = page.getByTestId('chat-evidence-sidebar');
    await expect(citationsCol).toContainText('馆藏文献');
    await expect(citationsCol).toContainText('0.4');
    await expect(citationsCol).toContainText('1.0.0+import.13');
    await expect(citationsCol).not.toContainText('来源：S0');

    // Zero overflow in locked scope bar state across 1440 / 768 / 390
    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      );
      expect(overflow, `Expected no overflow in locked scope bar at ${w}px`).toBe(false);
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // 5. Switch global top bar to alu -> session & locked bar stay intact; clicking `[1]` opens the Steel literature drawer
    await page.getByTestId('domain-selector').selectOption('alu');
    await expect(lockedBar).toBeVisible();
    await expect(citationsCol).toContainText('馆藏文献');
    await page.getByTestId('agent-answer-body').last().getByTestId('qa-inline-ref-1').click();
    await expect(page.getByTestId('literature-reader-drawer')).toBeVisible();
    await page.getByTestId('btn-close-lit-drawer').click();

    // 6. Click "新建对话切换知识库" -> unlocked selector reappears
    await expect(page.getByTestId('qa-scope-locked-bar')).toBeVisible();
    await page.getByTestId('btn-new-chat-switch-scope').click();
    await expect(page.getByTestId('qa-scope-selector')).toBeVisible();
    await expect(page.getByTestId('qa-scope-locked-bar')).toBeHidden();

    // 7. Data-driven suggested_questions from domain.json render directly via /api/v1/context without any jargons
    const steelDomainJsonPath = path.join(E2E_DATA_DIR, 'domains/steel/domain.json');
    const origSteelDomainJson = fs.readFileSync(steelDomainJsonPath, 'utf-8');
    try {
      const parsedMeta = JSON.parse(origSteelDomainJson) as Record<string, unknown>;
      const curatedQuestions = [
        '从炼铁、转炉炼钢、炉外精炼到连铸热轧，工艺路线如何衔接原料批次与设备条件？',
        '热轧与热处理的加热温度及冷却速率如何影响钢材晶相、组织组元与力学性能？',
        '钢材非金属夹杂物与表面缺欠深度如何开展检验评级、根因追溯与预防改进建议？',
      ];
      parsedMeta.suggested_questions = curatedQuestions;
      fs.writeFileSync(steelDomainJsonPath, JSON.stringify(parsedMeta, null, 2), 'utf-8');

      await page.reload();
      await page.getByTestId('domain-selector').selectOption('steel');
      await page.getByTestId('nav-chat').click();
      await page.getByTestId('btn-new-session').click();

      const curatedBtns = page.getByTestId('agent-starter-prompt');
      await expect(curatedBtns).toHaveCount(3);
      for (let i = 0; i < curatedQuestions.length; i += 1) {
        await expect(curatedBtns.nth(i)).toHaveText(curatedQuestions[i]);
      }
      await expect(page.locator('main')).not.toContainText('domain-rules.txt');
      await expect(page.locator('main')).not.toContainText('四环节成熟度');
      await expect(page.getByTestId('agent-message-list')).not.toContainText('允许关系路径');
    } finally {
      fs.writeFileSync(steelDomainJsonPath, origSteelDomainJson, 'utf-8');
    }
  });
  test('E2E-05: Modal draft import, Gate block, mandatory review comment, subgraph_upsert release + Git tag + offline HTML', async ({
    page,
    request,
    context,
  }, testInfo) => {
    await runReleaseAndGateWorkflowE2E(page, request, context, testInfo, E2E_DATA_DIR);
  });

  test('E2E-06: Evidence quote_kind distinction (verbatim_quote vs source_summary), split gap counters & G09 auto-downgrade', async ({
    page,
  }) => {
    await runEvidenceQuoteKindAndG09E2E(page);
  });

  test('E2E-07: Paper fulltext QA citation drawer (highlighted paragraph + inline PDF preview + excluded/cross-scope 403 + 1440/768/390 overflow)', async ({
    page,
  }) => {
    await runLiteratureCitationDrawerE2E(page);
  });

  test('E2E-08: Dual-agent hub (QA -> Builder bridge + XML upload + slash commands + read-only discussion + confirmed edit + deferred G11 submit + release)', async ({
    page,
  }) => {
    await runDualAgentBuilderE2E(page);
  });

  test('E2E-10: 本体图谱三视图切面（继承与属性树 / 实体关系图胶囊 / 实体类型青瓷簇 L1-L2-全量零跳动折叠）', async ({
    page,
  }) => {
    await runAtlasFullOverviewAndFocusE2E(page);
  });

  test('E2E-11: 建本体成果工作台类树层级点击跳转、L1->L3逐层审核表与父子下钻、排除计数联动与图谱大图展开弹窗', async ({
    page,
  }) => {
    await runBuilderLayeredReviewAndGraphModalE2E(page);
  });

  test('E2E-12: 纯领域知识问答（无本体芯片/无建模尾巴）、联网补充开关 ON/OFF 切换、馆藏与外部检索双类卡、同文献不同页码精准落页与三端零溢出', async ({
    page,
  }) => {
    await runPureKnowledgeQaWebSearchAndMultiPageE2E(page);
  });

  test('E2E-13: 方案 B 左文右画板双舞台（首屏->双舞台切换、会话抽屉折叠、查阅轨迹胶囊、图解锚点卡联动、4宫格工序详情+KPI、ECharts+镜像宽表、KaTeX公式、[1]悬浮预览卡、短问默认证据Tab、多轮绑定与三端零溢出）', async ({
    page,
  }) => {
    await runSplitResearchCanvasVariantBE2E(page);
  });

  test('E2E-14: 智能体多会话隔离并发运行（QA 流式期间新建对话/切换知识库/历史会话/建本体互不阻塞、双会话并发流、仅停止当前会话不影响后台）', async ({
    page,
  }) => {
    await runConcurrentIsolatedSessionsE2E(page);
  });
});
