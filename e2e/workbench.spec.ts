import { expect, test, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const MATERIALS_DIR =
  process.env.ONTOLOGY_MATERIALS_DIR || '/Users/dp/.orca/bots/ontology-workbench/materials';
const E2E_DATA_DIR = process.env.ONTOLOGY_E2E_DATA_DIR || '/tmp/ontology-workbench-e2e-data';

async function assertZeroOverflowAllTabs(page: Page, width: number, height: number) {
  await page.setViewportSize({ width, height });
  for (const tabTestId of ['nav-atlas', 'nav-chat', 'nav-maturity', 'nav-releases']) {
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

    // Domain & version switching via top-bar dropdowns (UI-SPEC v1 §5)
    const domainSelect = page.getByTestId('domain-selector');
    await expect(domainSelect).toBeVisible();

    await domainSelect.selectOption('steel');
    await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
    await expect(page.getByTestId('atlas-tree')).toBeVisible();
    await expect(page.getByTestId('atlas-echarts-canvas').locator('canvas')).toBeVisible();

    await domainSelect.selectOption('alu');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.15');
    await expect(page.getByTestId('atlas-tree')).toContainText('制造对象');

    await domainSelect.selectOption('lfp');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // Verify UI-SPEC v1 Neutral Tooling + Ink Blue (#2f5d8a) theme & unified sans-serif typography
    await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(247, 247, 245)');
    await expect(page.locator('body')).toHaveCSS('color', 'rgb(31, 35, 40)');
    await expect(page.getByTestId('nav-atlas')).toHaveCSS(
      'border-bottom-color',
      'rgb(47, 93, 138)',
    );
    await expect(page.getByTestId('nav-atlas')).toHaveCSS('color', 'rgb(47, 93, 138)');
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

    // On-demand graph labels switch in toolbar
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

  test('E2E-02: Concise 3x4 maturity matrix, alu.quality empty state, detail pane & click-through to Atlas', async ({
    page,
  }) => {
    await page.goto('/');

    // Global 3x4 maturity matrix (no separate drawer button in top bar)
    await page.getByTestId('nav-maturity').click();
    const matrix = page.getByTestId('maturity-matrix');
    await expect(matrix).toBeVisible();
    await expect(page.getByTestId('maturity-seed-notice')).toContainText('seed_demo');
    await expect(page.getByTestId('maturity-empty-demo-legend')).toContainText(
      'alu.quality=0 仅演示空态',
    );

    const aluQualityCell = page.getByTestId('maturity-cell-alu-quality');
    await expect(aluQualityCell).toContainText('L0 尚无本体');

    // Click LFP x characterize -> right pane displays evidence/confirmer/node count -> "在图谱中查看"
    await page.getByTestId('maturity-cell-lfp-characterize').click();
    const detailPane = page.getByTestId('maturity-cell-detail');
    await expect(detailPane).toContainText('L2 可审');
    await expect(detailPane).toContainText('映射到该环节的受控条目');

    // Single primary button check
    await expect(page.locator('button.btn-primary')).toHaveCount(1);

    await page.getByTestId('btn-maturity-view-in-atlas').click();
    await expect(page.getByTestId('domain-selector')).toHaveValue('lfp');
    await expect(page.getByTestId('stage-filter-characterize')).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await expect(page.getByTestId('atlas-tree')).toContainText('检测活动');
  });

  test('E2E-03: De-inflated gap counts on Steel & LFP, drawer category breakdown & proposal creation', async ({
    page,
  }) => {
    await page.goto('/');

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
    // while 39 in_graph_missing_anchor and 6 missing_source_file are counted separately (never mixed)
    await page.getByTestId('domain-selector').selectOption('lfp');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');
    await expect(page.getByTestId('gap-actionable-badge')).toHaveText('14');

    await page.getByTestId('btn-gap-drawer').click();
    const gapDrawer = page.getByTestId('gap-drawer');
    await expect(gapDrawer).toBeVisible();
    await expect(page.getByTestId('gap-split-summary')).toContainText(
      '待专家审定 8 条 · 已入图，缺证据锚点 39 条',
    );

    // Verify split factual gap categories display separate non-overlapping counts
    await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText('8');
    await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText('39');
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
    await expect(page.getByTestId('chat-evidence-sidebar')).toBeVisible();
    await expect(page.getByTestId('agent-chat-input')).toHaveValue(/喷雾干燥/);
    await expect(page.locator('button.btn-primary')).toHaveCount(1);

    // Verify left session sidebar and right citation sidebar are collapsible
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
    await expect(page.getByTestId('agent-answer-body').first()).toContainText('E28ec1092f3');
    // Markdown <strong> rendered properly instead of literal **
    await expect(page.getByTestId('agent-answer-body').first().locator('strong').first()).toBeVisible();
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('tokens');
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('bash');
    await expect(page.getByTestId('chat-evidence-sidebar')).toContainText('1.0.0+import.13');

    // Click right-column "在图谱中定位" -> Atlas
    await page.getByTestId('btn-locate-in-atlas-E28ec1092f3').click();
    await expect(page.getByTestId('nav-atlas')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('喷雾干燥');

    // Return to nav-chat, verify streaming Markdown + XSS defense + clickable [code @ version | ...] chip
    await page.getByTestId('nav-chat').click();
    await page.getByTestId('btn-new-session').click();
    await expect(page.getByTestId('agent-message-list')).not.toContainText('喷雾干燥到水分测定');

    // Route mock SSE stream containing multi-chunk Markdown + XSS payloads
    const streamedMarkdown = [
      '### 喷雾干燥工艺要点\n\n',
      '- 核心步骤：**[喷雾干燥 · E28ec1092f3]** 依据 [E28ec1092f3 @ 1.0.0+import.13 | LFPP_6326ba4a7a/10.1038/s41598-025-99729-8]\n',
      '- 入口温度：`sprayInletTemperature` [示例](javascript:alert(9)) [参考](https://example.org/doc)\n\n',
      '> 原文引句：the slurry was spray dried to obtain the precursor\n\n',
      '```json\n{"step": "spray_dry"}\n```\n\n',
      '<img src=x onerror="window.__xss_fired=true"><script>window.__xss_script=true</script>',
    ];

    await page.route('**/api/v1/agent/chat', async (route) => {
      const sseBody = [
        `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-md-sess', scopes: [{ domain_id: 'lfp', version: '1.0.0+import.13' }], scope_locked: true, model: 'mock-md' })}\n\n`,
        `event: tool_start\ndata: ${JSON.stringify({ id: 'mock-tc-1', tool: 'bash', command: 'python -m workbench.cli query detail --domain lfp --term 喷雾干燥', description: '查询喷雾干燥的概念定义与文献样例' })}\n\n`,
        `event: tool_end\ndata: ${JSON.stringify({ id: 'mock-tc-1', tool: 'bash', command: 'python -m workbench.cli query detail --domain lfp --term 喷雾干燥', description: '查询喷雾干燥的概念定义与文献样例', exit_code: 0, output: '{"found":true}', truncated: false, duration_ms: 12 })}\n\n`,
        ...streamedMarkdown.map((chunk) => `event: delta\ndata: ${JSON.stringify({ text: chunk })}\n\n`),
        `event: citations\ndata: ${JSON.stringify({ citations: [{ code: 'E28ec1092f3', name: '喷雾干燥', domain_id: 'lfp', version: '1.0.0+import.13', source_id: 'LFPP_6326ba4a7a', doi: '10.1038/s41598-025-99729-8' }, { code: 'E3792dae1dc', name: '工艺执行', domain_id: 'lfp', version: '1.0.0+import.13', source_id: 'S0', source_note: 'S0' }], draft_files: [] })}\n\n`,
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
    await expect(scopeSelector).toContainText('选择本次对话回答所依据的本体图谱（发送首问后锁定）');
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-version-steel')).toHaveValue('0.4');
    await expect(page.getByTestId('qa-scope-version-lfp')).toHaveValue('1.0.0+import.13');

    // Unchecking the only selected graph disables send and displays lightweight hint
    await page.getByTestId('qa-scope-option-steel').click();
    await expect(page.getByTestId('qa-scope-empty-hint')).toContainText('请至少选择一个本体图谱');
    await page.getByTestId('agent-chat-input').fill('对比 材料批次 与 喷雾干燥 的定义与文献依据');
    await expect(page.getByTestId('btn-agent-send')).toBeDisabled();

    // Select all published graphs, then uncheck alu -> steel + lfp multi-graph selection
    await page.getByTestId('qa-scope-select-all').click();
    await expect(page.getByTestId('qa-scope-select-all')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-alu')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'true');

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
    await expect(lockedBar).toContainText('已锁定图谱');
    await expect(lockedBar).toContainText('0.4');
    await expect(lockedBar).toContainText('1.0.0+import.13');
    await expect(page.getByTestId('btn-new-chat-switch-scope')).toBeVisible();

    // Verify multi-graph citations from BOTH steel (MaterialBatch) and lfp (E28ec1092f3)
    const citationsCol = page.getByTestId('chat-evidence-sidebar');
    await expect(citationsCol).toContainText('材料批次');
    await expect(citationsCol).toContainText('喷雾干燥');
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

    // 5. Switch global top bar to alu -> session & locked bar stay intact; clicking "在图谱中定位" on steel citation switches top bar to steel@0.4 & focuses MaterialBatch
    await page.getByTestId('domain-selector').selectOption('alu');
    await expect(lockedBar).toBeVisible();
    await expect(citationsCol).toContainText('材料批次');

    await page.getByTestId('btn-locate-in-atlas-MaterialBatch').click();
    await expect(page.getByTestId('nav-atlas')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('domain-selector')).toHaveValue('steel');
    await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('材料批次');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('MaterialBatch');

    // 6. Return to chat & click "新建对话切换图谱" -> unlocked selector reappears
    await page.getByTestId('nav-chat').click();
    await expect(page.getByTestId('qa-scope-locked-bar')).toBeVisible();
    await page.getByTestId('btn-new-chat-switch-scope').click();
    await expect(page.getByTestId('qa-scope-selector')).toBeVisible();
    await expect(page.getByTestId('qa-scope-locked-bar')).toBeHidden();
  });

  test('E2E-05: Modal draft import, Gate block, mandatory review comment, subgraph_upsert release + Git tag + offline HTML', async ({
    page,
    request,
    context,
  }, testInfo) => {
    await page.goto('/');
    await page.getByTestId('domain-selector').selectOption('lfp');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    await page.getByTestId('nav-releases').click();

    // 1. Open Import Modal -> bad inheritance cycle draft -> StructuralGate blocks
    await page.getByTestId('btn-open-import-modal').click();
    await expect(page.getByTestId('draft-import-modal')).toBeVisible();
    const badDraftPayload = {
      draft_id: 'e2e-bad-cycle',
      title: 'E2E 坏补丁（继承环路）',
      draft_label: 'V0.2-bad',
      upserts: {
        entity_types: [
          {
            code: 'EcycleA',
            name: '环路节点A',
            definition: '测试环路阻断',
            parent: 'EcycleB',
            iri: 'urn:kg:e2e:EcycleA',
            module: '材料',
            audit_status: '正式采用；测试门禁',
            evidence: [{ source_id: 'S0', location: 'test', quote: 'test' }],
          },
          {
            code: 'EcycleB',
            name: '环路节点B',
            definition: '测试环路阻断',
            parent: 'EcycleA',
            iri: 'urn:kg:e2e:EcycleB',
            module: '材料',
            audit_status: '正式采用；测试门禁',
            evidence: [{ source_id: 'S0', location: 'test', quote: 'test' }],
          },
        ],
      },
    };
    await page.getByTestId('import-mode-subgraph_upsert').click();
    await page.getByTestId('draft-json-input').fill(JSON.stringify(badDraftPayload, null, 2));
    await page.getByTestId('btn-import-draft-json').click();
    await expect(page.getByTestId('draft-import-modal')).toBeHidden();

    await expect(page.getByTestId('structural-gate-report')).toContainText('门禁拦截');
    await expect(page.getByTestId('structural-gate-report')).toContainText('G05');
    await expect(page.getByTestId('btn-approve-release')).toBeDisabled();

    // Reject requires mandatory review comment
    await expect(page.getByTestId('btn-reject-draft')).toBeDisabled();

    const blockedResp = await request.post(
      '/api/v1/domains/lfp/drafts/e2e-bad-cycle/release',
      { data: { new_version: '1.0.0+import.99', release_notes: 'should block' } },
    );
    expect(blockedResp.status()).toBe(422);

    await page.getByTestId('review-comment-input').fill('存在继承环路，驳回整改');
    await expect(page.getByTestId('btn-reject-draft')).toBeEnabled();
    await page.getByTestId('btn-reject-draft').click();
    await expect(page.getByTestId('draft-list-item-e2e-bad-cycle')).toContainText('已驳回');

    // 2. Import valid subgraph_upsert incremental draft -> preserves all 159 existing entities
    await page.getByTestId('btn-open-import-modal').click();
    const goodDraftPayload = {
      draft_id: 'e2e-good-nano-grain',
      title: 'LFP 一次颗粒细化：补充纳米一次晶粒',
      draft_label: 'V0.2',
      upserts: {
        entity_types: [
          {
            code: 'EnanoPrimary01',
            name: '纳米一次晶粒',
            definition: '构成磷酸铁锂一次颗粒的纳米尺度单晶晶粒单元，避免与二次团聚颗粒层级混淆。',
            parent: 'Ef53cd7b679',
            iri: 'urn:kg:e2e:EnanoPrimary01',
            module: '材料',
            why_needed: '区分纳米一次晶粒与微米二次颗粒团聚体层级',
            source_note: '10.3390/ma12060842 | 3.1',
            audit_status: '正式采用；原始研究连续原文与实际角色已核对',
            adoption_status: '用户已确认并发布；来源声明未独立核验',
            evidence: [
              {
                source_id: 'LFPP_0107c08b61',
                location: '3.1. Physical Characterizations',
                quote: 'a random aggregation phenomenon of LFP primary nanoparticles',
                doi: '10.3390/ma12060842',
              },
            ],
          },
        ],
      },
    };
    await page.getByTestId('import-mode-subgraph_upsert').click();
    await page.getByTestId('draft-json-input').fill(JSON.stringify(goodDraftPayload, null, 2));
    await page.getByTestId('btn-import-draft-json').click();
    await expect(page.getByTestId('draft-import-modal')).toBeHidden();

    await expect(page.getByTestId('structural-gate-report')).toContainText('门禁通过');
    await expect(page.getByTestId('patch-diff-viewer')).toContainText('新增 1');
    await expect(page.getByTestId('patch-diff-viewer')).toContainText('EnanoPrimary01');
    await expect(page.getByTestId('patch-diff-graph').locator('canvas')).toBeVisible();
    await expect(page.getByTestId('release-version-input')).toHaveValue('1.0.0+import.14');

    // Download draft offline HTML & verify UI-SPEC palette & zero external links
    const [draftDownload] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('btn-export-draft-html').click(),
    ]);
    const draftHtmlPath = testInfo.outputPath('lfp-draft-e2e-good-nano-grain.html');
    await draftDownload.saveAs(draftHtmlPath);
    const draftHtmlContent = fs.readFileSync(draftHtmlPath, 'utf-8');
    expect(draftHtmlContent).toContain('纳米一次晶粒');
    expect(draftHtmlContent).toContain('#f7f7f5');
    expect(draftHtmlContent).toContain('#2f5d8a');
    expect(draftHtmlContent).not.toMatch(/<script[^>]+src=["']https?:\/\//i);
    expect(draftHtmlContent).not.toMatch(/<link[^>]+href=["']https?:\/\//i);

    // Preview red/green Diff in AtlasCanvas & exit back
    await page.getByTestId('btn-preview-diff-atlas').click();
    await expect(page.getByTestId('atlas-diff-banner')).toContainText('LFP 一次颗粒细化');
    await page.getByRole('button', { name: '退出红绿 Diff 预览' }).click();
    await expect(page.getByTestId('atlas-diff-banner')).toHaveCount(0);
    await page.getByTestId('nav-releases').click();
    await page.getByTestId('draft-list-item-e2e-good-nano-grain').click();

    // Verify subgraph_upsert preserved all 159 baseline entities (159 + 1 = 160)
    const detailApi = await request.get('/api/v1/domains/lfp/drafts/e2e-good-nano-grain');
    expect(detailApi.status()).toBe(200);
    const detailJson = await detailApi.json();
    expect(detailJson.merged_bundle.entity_types.length).toBe(160);

    // 3. Approve & Release (requires mandatory review comment)
    await expect(page.getByTestId('btn-approve-release')).toBeDisabled();
    await page.getByTestId('review-comment-input').fill('核对 10.3390/ma12060842 原文无误，准予发版');
    await expect(page.getByTestId('btn-approve-release')).toBeEnabled();
    await page.getByTestId('btn-approve-release').click();

    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.14');
    await expect(page.getByTestId('git-release-timeline')).toContainText('lfp/1.0.0+import.14');
    await expect(page.getByTestId('git-release-timeline')).toContainText('draft:e2e-good-nano-grain');

    const releaseDir = path.join(E2E_DATA_DIR, 'domains/lfp/releases/1.0.0+import.14');
    for (const fileName of [
      'bundle.json',
      'ontology.json',
      'domain-rules.txt',
      'atlas.html',
      'manifest.json',
    ]) {
      expect(fs.existsSync(path.join(releaseDir, fileName))).toBe(true);
    }

    const gitTagOut = execFileSync(
      'git',
      ['-C', E2E_DATA_DIR, 'tag', '-l', 'lfp/1.0.0+import.14'],
      { encoding: 'utf-8' },
    ).trim();
    expect(gitTagOut).toBe('lfp/1.0.0+import.14');

    // 4. Switch versions in AtlasCanvas & export offline single-file HTML
    await page.getByTestId('nav-atlas').click();
    await page.getByTestId('atlas-search-input').fill('纳米一次晶粒');
    await expect(page.getByTestId('atlas-tree')).toContainText('纳米一次晶粒');

    await page.getByTestId('version-selector').selectOption('1.0.0+import.13');
    await expect(page.getByTestId('atlas-tree')).not.toContainText('纳米一次晶粒');

    await page.getByTestId('version-selector').selectOption('1.0.0+import.14');
    await expect(page.getByTestId('atlas-tree')).toContainText('纳米一次晶粒');

    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('btn-export-offline-html').click(),
    ]);
    const offlineHtmlPath = testInfo.outputPath('lfp-1.0.0+import.14-atlas.html');
    await download.saveAs(offlineHtmlPath);
    const htmlContent = fs.readFileSync(offlineHtmlPath, 'utf-8');
    expect(htmlContent).not.toMatch(/<script[^>]+src=["']https?:\/\//i);
    expect(htmlContent).not.toMatch(/<link[^>]+href=["']https?:\/\//i);

    const offlineContext = await context.browser()!.newContext();
    await offlineContext.route(/^https?:\/\//i, (route) => route.abort());
    const offlinePage = await offlineContext.newPage();
    const pageErrors: string[] = [];
    offlinePage.on('pageerror', (err) => pageErrors.push(err.message));

    await offlinePage.goto(`file://${offlineHtmlPath}`);
    await expect(offlinePage.locator('header')).toContainText('1.0.0+import.14');
    await expect(offlinePage.locator('#chart canvas')).toBeVisible();
    await offlinePage.locator('#search-input').fill('纳米一次晶粒');
    await offlinePage.locator('#catalog-list button').first().click();
    await expect(offlinePage.locator('#inspector-body')).toContainText('纳米一次晶粒');
    await expect(offlinePage.locator('#inspector-body')).toContainText('EnanoPrimary01');
    expect(pageErrors).toEqual([]);
    await offlineContext.close();
  });

  test('E2E-06: Evidence quote_kind distinction (verbatim_quote vs source_summary), split gap counters & G09 auto-downgrade', async ({
    page,
  }) => {
    await page.goto('/');

    // 1. Verbatim quote display on LFP 1.0.0+import.13 (喷雾干燥 E28ec1092f3): quotes + location + 原文引句 badge
    await page.getByTestId('domain-selector').selectOption('lfp');
    await page.getByTestId('version-selector').selectOption('1.0.0+import.13');
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();

    const evidenceSection = page.getByTestId('atlas-evidence-section');
    await expect(evidenceSection.getByTestId('badge-verbatim-quote')).toHaveText('原文引句');
    await expect(evidenceSection.getByTestId('evidence-location')).toContainText(
      'LFP preparation ¶1',
    );
    await expect(evidenceSection.getByTestId('evidence-modeling-reason')).toBeVisible();
    const verbatimText = await evidenceSection
      .getByTestId('evidence-verbatim-quote')
      .innerText();
    expect(verbatimText.trim().startsWith('“')).toBe(true);
    expect(verbatimText.trim().endsWith('”')).toBe(true);
    expect(verbatimText).toContain('the slurry was spray dried to obtain the precursor');

    // 2. Source summary display on LFP (喷雾干燥粉 Eedf8db47ab) and Steel 0.4 (材料批次 MaterialBatch):
    //    NO quotation marks + 来源摘要 badge
    await page.getByTestId('atlas-tree').getByText('喷雾干燥粉', { exact: true }).first().click();
    await expect(evidenceSection.getByTestId('badge-source-summary')).toHaveText('来源摘要');
    await expect(evidenceSection.getByTestId('evidence-verbatim-quote')).toHaveCount(0);
    const lfpSummaryText = await evidenceSection
      .getByTestId('evidence-summary-text')
      .innerText();
    expect(lfpSummaryText.trim().startsWith('“')).toBe(false);
    expect(lfpSummaryText.trim().endsWith('”')).toBe(false);

    await page.getByTestId('domain-selector').selectOption('steel');
    await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
    await page.getByTestId('atlas-search-input').fill('材料批次');
    await page.getByTestId('atlas-tree').getByText('材料批次', { exact: true }).first().click();
    await expect(evidenceSection.getByTestId('badge-source-summary').first()).toHaveText(
      '来源摘要',
    );
    await expect(evidenceSection.getByTestId('evidence-verbatim-quote')).toHaveCount(0);
    const steelSummaryText = await evidenceSection
      .getByTestId('evidence-summary-text')
      .first()
      .innerText();
    expect(steelSummaryText.trim().startsWith('“')).toBe(false);
    expect(steelSummaryText.trim().endsWith('”')).toBe(false);
    await page.getByTestId('atlas-search-input').fill('');

    // 3. Split gap counts on Aluminum 1.0.0+import.15: 19 待专家审定 + 6 历史待确认 = 25 actionable;
    //    58 已入图，缺证据锚点 tracked separately without inflating actionable count
    await page.getByTestId('domain-selector').selectOption('alu');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.15');
    await expect(page.getByTestId('gap-actionable-badge')).toHaveText('25');
    await page.getByTestId('btn-gap-drawer').click();
    const aluDrawer = page.getByTestId('gap-drawer');
    await expect(aluDrawer).toBeVisible();
    await expect(page.getByTestId('gap-split-summary')).toContainText(
      '待专家审定 19 条 · 已入图，缺证据锚点 58 条',
    );
    await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText('19');
    await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText('58');
    await page.getByTestId('gap-filter-in_graph_missing_anchor').click();
    await expect(aluDrawer).toContainText('已入图正式词项');
    await aluDrawer.getByRole('button', { name: '关闭' }).click();

    // 4. G09 verbatim gate auto-downgrades an unverified formal term in a new draft to 设计候选
    await page.getByTestId('domain-selector').selectOption('lfp');
    await page.getByTestId('nav-releases').click();
    await page.getByTestId('btn-open-import-modal').click();
    const summaryDraftPayload = {
      draft_id: 'e2e-g09-downgrade',
      title: 'G09 非逐字引句自动降为候选验证',
      draft_label: 'V0.3-g09',
      upserts: {
        entity_types: [
          {
            code: 'EsummaryOnly01',
            name: '前驱体球形团聚颗粒',
            definition: '喷雾干燥形成的一次纳米颗粒球形团聚中间产物，用于验证 G09 非逐字摘要自动降级。',
            parent: 'Ef53cd7b679',
            module: '材料',
            audit_status: '正式采用；草稿初始拟定为正式词项',
            evidence: [
              {
                source_id: 'LFPP_0107c08b61',
                location: '3.1',
                quote: '中文概括摘要：LFP 一次纳米颗粒呈现随机团聚现象（非原文逐字引句）',
                modeling_reason: '区分喷雾干燥前驱体球形团聚颗粒与纳米一次晶粒',
                doi: '10.3390/ma12060842',
              },
            ],
          },
        ],
      },
    };
    await page.getByTestId('import-mode-subgraph_upsert').click();
    await page
      .getByTestId('draft-json-input')
      .fill(JSON.stringify(summaryDraftPayload, null, 2));
    await page.getByTestId('btn-import-draft-json').click();
    await expect(page.getByTestId('draft-import-modal')).toBeHidden();

    const gateReport = page.getByTestId('structural-gate-report');
    await expect(gateReport).toContainText('门禁通过');
    await expect(gateReport).toContainText('已自动降级为候选（待专家审定）');
    await expect(gateReport).toContainText('EsummaryOnly01');
    await expect(gateReport).toContainText('G09');
  });

  test('E2E-07: Paper fulltext QA citation drawer (highlighted paragraph + inline PDF preview + excluded/cross-scope 403 + 1440/768/390 overflow)', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('domain-selector').selectOption('lfp');
    await page.getByTestId('version-selector').selectOption('1.0.0+import.13');
    await page.getByTestId('nav-chat').click();
    await page.getByTestId('btn-new-session').click();

    // 1. Ask about 喷雾干燥 on LFP -> verify citation card shows verbatim quote, location, and paper action buttons
    await page
      .getByTestId('agent-chat-input')
      .fill('喷雾干燥的定义与制备参数原文依据是什么？');
    await page.getByTestId('btn-agent-send').click();

    await expect(page.locator('button.btn-primary')).toHaveCount(1);
    const citationsCol = page.getByTestId('chat-evidence-sidebar');
    await expect(citationsCol.getByTestId('qa-badge-verbatim-quote').first()).toHaveText(
      '原文引句',
    );
    await expect(citationsCol.getByTestId('qa-citation-location').first()).toContainText(
      'LFP preparation ¶1',
    );
    await expect(citationsCol.getByTestId('qa-citation-verbatim-quote').first()).toContainText(
      'the slurry was spray dried to obtain the precursor',
    );

    const viewTextBtn = citationsCol.getByTestId('btn-view-paper-text-LFPP_6326ba4a7a').first();
    const viewPdfBtn = citationsCol.getByTestId('btn-view-paper-pdf-LFPP_6326ba4a7a').first();
    await expect(viewTextBtn).toBeVisible();
    await expect(viewPdfBtn).toBeEnabled();

    // 2. Click "查看原文段落" -> opens LiteratureReaderDrawer with highlighted target paragraph & quote mark
    await viewTextBtn.click();
    const drawer = page.getByTestId('literature-reader-drawer');
    await expect(drawer).toBeVisible();
    await expect(drawer.getByTestId('lit-drawer-title')).toContainText(
      'Effect of impurities in FePO4 raw materials',
    );
    await expect(drawer.getByTestId('lit-drawer-doi')).toContainText(
      '10.1038/s41598-025-99729-8',
    );
    await expect(drawer.getByTestId('lit-drawer-location')).toContainText(
      'LFP preparation ¶1',
    );
    const highlightedBlock = drawer.getByTestId('lit-block-highlighted');
    await expect(highlightedBlock).toBeVisible();
    await expect(highlightedBlock.getByTestId('lit-target-badge')).toHaveText('命中段落');
    await expect(highlightedBlock.getByTestId('lit-quote-highlight')).toContainText(
      'the slurry was spray dried to obtain the precursor',
    );

    // Zero horizontal overflow across 1440 / 768 / 390 while parsed fulltext drawer is open
    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      );
      expect(overflow, `Expected no overflow in parsed text drawer at ${w}px`).toBe(false);
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // 3. Switch to "原版 PDF" preview tab -> verify inline PDF iframe & open-in-new-tab link
    await drawer.getByTestId('btn-lit-tab-pdf').click();
    const pdfIframe = drawer.getByTestId('lit-pdf-iframe');
    await expect(pdfIframe).toBeVisible();
    const iframeSrc = await pdfIframe.getAttribute('src');
    expect(iframeSrc).toContain('/api/v1/domains/lfp/literature/LFPP_6326ba4a7a/pdf');
    await expect(drawer.getByTestId('link-open-pdf-new-tab')).toHaveAttribute(
      'href',
      /\/api\/v1\/domains\/lfp\/literature\/LFPP_6326ba4a7a\/pdf/,
    );

    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      );
      expect(overflow, `Expected no overflow in PDF preview drawer at ${w}px`).toBe(false);
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // Capture locked LFP session_id from iframe src for cross-scope API boundary verification
    const sidMatch = (iframeSrc || '').match(/session_id=([^&#]+)/);
    const lfpLockedSessionId = sidMatch ? decodeURIComponent(sidMatch[1]) : '';
    expect(lfpLockedSessionId.length).toBeGreaterThan(4);

    await drawer.getByTestId('btn-close-lit-drawer').click();
    await expect(drawer).toBeHidden();

    // 4. Steel 0.4 question -> verify source_summary honesty (no fake quotation marks) + PDF preview
    await page.getByTestId('domain-selector').selectOption('steel');
    await page.getByTestId('btn-new-session').click();
    await page.getByTestId('agent-chat-input').fill('请说明 材料批次 的定义与来源依据');
    await page.getByTestId('btn-agent-send').click();

    await expect(citationsCol.getByTestId('qa-badge-source-summary').first()).toHaveText(
      '来源摘要',
    );
    const steelSummaryCardText = await citationsCol
      .getByTestId('qa-citation-summary-text')
      .first()
      .innerText();
    expect(steelSummaryCardText.trim().startsWith('“')).toBe(false);
    expect(steelSummaryCardText.trim().endsWith('”')).toBe(false);
    const steelAnswerBody = await page.getByTestId('agent-answer-body').last().innerText();
    expect(steelAnswerBody).toContain('来源摘要');
    expect(steelAnswerBody).not.toContain('“试验钢熔炼');

    // 5. Security API checks: valid inline PDF stream, excluded_pending_review 403, cross-scope session 403, non-PDF 404
    const pdfResp = await page.request.get(
      '/api/v1/domains/lfp/literature/LFPP_6326ba4a7a/pdf',
    );
    expect(pdfResp.status()).toBe(200);
    expect(pdfResp.headers()['content-type']).toContain('application/pdf');
    expect(pdfResp.headers()['content-disposition']).toContain('inline');
    const pdfHead = (await pdfResp.body()).subarray(0, 5).toString('utf-8');
    expect(pdfHead).toBe('%PDF-');

    const exclDetailResp = await page.request.get(
      '/api/v1/domains/lfp/literature/LFPP_c62a767f1a',
    );
    expect(exclDetailResp.status()).toBe(403);
    const exclPdfResp = await page.request.get(
      '/api/v1/domains/lfp/literature/LFPP_c62a767f1a/pdf',
    );
    expect(exclPdfResp.status()).toBe(403);

    const crossScopeDetail = await page.request.get(
      `/api/v1/domains/steel/literature/E10?session_id=${encodeURIComponent(lfpLockedSessionId)}`,
    );
    expect(crossScopeDetail.status()).toBe(403);
    const crossScopePdf = await page.request.get(
      `/api/v1/domains/steel/literature/E10/pdf?session_id=${encodeURIComponent(lfpLockedSessionId)}`,
    );
    expect(crossScopePdf.status()).toBe(403);

    const noPdfDetail = await page.request.get(
      '/api/v1/domains/alu/literature/BONNELL_EXTRUSION_PROCESS',
    );
    expect(noPdfDetail.status()).toBe(200);
    expect((await noPdfDetail.json()).has_pdf).toBe(false);
    const noPdfStream = await page.request.get(
      '/api/v1/domains/alu/literature/BONNELL_EXTRUSION_PROCESS/pdf',
    );
    expect(noPdfStream.status()).toBe(404);
  });

  test('E2E-08: Online extraction workspace (XML upload + 4-source search + 409 lock conflict + G11 review + selective term release & 1440/768/390 zero overflow)', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('domain-selector').selectOption('lfp');
    await page.getByTestId('nav-releases').click();

    // Switch to 在线建本体抽取 sub-tab inside ReviewReleaseCenter (zero top-bar DomainShell/App navigation modification)
    await page.getByTestId('tab-online-extraction').click();
    const workspace = page.getByTestId('online-extraction-workspace');
    await expect(workspace).toBeVisible();
    await expect(page.locator('button.btn-primary')).toHaveCount(1);

    // 1. Upload a JATS XML paper into domain literature library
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

    await page.getByTestId('lit-upload-file-input').setInputFiles({
      name: 'e2e08_thermal_conditioning.xml',
      mimeType: 'application/xml',
      buffer: Buffer.from(sampleJatsXml, 'utf-8'),
    });
    await page.getByTestId('btn-lit-upload').click();
    const uploadFeedback = page.getByTestId('lit-upload-feedback');
    await expect(uploadFeedback).toBeVisible();
    await expect(uploadFeedback).toContainText('文献已入库并自动勾选');
    await expect(page.getByTestId('domain-literature-list')).toContainText(
      'Thermal Conditioning and Interfacial Layer Characterization',
    );

    // 2. Run 4-source academic search & select first OA candidate
    await page.getByTestId('lit-search-query-input').fill('LiFePO4 thermal conditioning');
    await page.getByTestId('btn-lit-search').click();
    const searchResults = page.getByTestId('lit-search-results');
    await expect(searchResults).toBeVisible();
    await expect(page.getByTestId('lit-search-candidate-card').first()).toBeVisible();
    await page.getByTestId('chk-search-cand-0').check();

    // Zero horizontal overflow across 1440 / 768 / 390 on online extraction panel with search candidates visible
    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      );
      expect(overflow, `Expected no horizontal overflow in online extraction at ${w}px`).toBe(
        false,
      );
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // 3. Fill topic & start extraction job; pass stub_delay_ms=2200 to real backend on first POST so 2nd click deterministically hits real 409 lock!
    await page
      .getByTestId('extract-topic-input')
      .fill('磷酸铁锂前驱体受控热调质工序与界面层表征概念补充');
    await page
      .getByTestId('extract-boundary-input')
      .fill('仅抽取通用工艺工序与显微表征活动，不将具体实验批次或氮气流量数值建为类');

    let jobPostCount = 0;
    await page.route('**/api/v1/extraction/jobs', async (route) => {
      if (route.request().method() === 'POST') {
        jobPostCount += 1;
        const orig = JSON.parse(route.request().postData() || '{}');
        if (jobPostCount === 1) {
          orig.stub_delay_ms = 2200;
        }
        await route.continue({ postData: JSON.stringify(orig) });
        return;
      }
      await route.continue();
    });

    await page.getByTestId('btn-start-extraction').click();
    await expect(page.getByTestId('extraction-job-panel')).toBeVisible();

    // Immediately trigger a concurrent start while job #1 holds .workbench/extraction.lock -> verify 409 Conflict banner!
    await page.getByTestId('btn-start-extraction').click();
    const conflictBanner = page.getByTestId('extraction-lock-conflict-banner');
    await expect(conflictBanner).toBeVisible();
    await expect(conflictBanner).toContainText('409 Conflict');
    await expect(conflictBanner).toContainText('运行中任务：');

    await page.unroute('**/api/v1/extraction/jobs');

    // Wait for extraction job completion & verify single primary CTA shifts to "查看并审阅待审草稿"
    await expect(page.getByTestId('extraction-succeeded-banner')).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByTestId('extraction-job-status-badge')).toContainText('已完成');
    await expect(page.locator('button.btn-primary')).toHaveCount(1);

    // 4. Jump to generated pending draft -> verify G11 independent review panel, fulltext drawer & per-term checkboxes
    await page.getByTestId('btn-jump-to-generated-draft').click();
    await expect(page.getByTestId('structural-gate-report')).toContainText('门禁通过');
    await expect(page.getByTestId('g11-auto-review-panel')).toBeVisible();
    await expect(page.getByTestId('g11-auto-review-panel')).toContainText(
      'ontology-auto-review-v1',
    );
    await expect(page.getByTestId('term-selection-summary')).toContainText('已选 4 / 共 4 项');

    // Zero horizontal overflow across 1440 / 768 / 390 on draft review panel with G11 review & term checkboxes
    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      );
      expect(overflow, `Expected no horizontal overflow in selective draft review at ${w}px`).toBe(
        false,
      );
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // Discover the added parent stage checkbox & leaf child step checkbox
    const stageChk = page.locator('[data-testid^="chk-release-term-ThermalConditioningStage"]').first();
    const stepChk = page.locator('[data-testid^="chk-release-term-ControlledAtmosphereStep"]').first();
    const stepTestId = (await stepChk.getAttribute('data-testid')) || '';
    const stepCode = stepTestId.replace('chk-release-term-', '');
    const stageTestId = (await stageChk.getAttribute('data-testid')) || '';
    const stageCode = stageTestId.replace('chk-release-term-', '');
    expect(stepCode.length).toBeGreaterThan(5);
    expect(stageCode.length).toBeGreaterThan(5);

    // Open fulltext paragraph drawer directly from draft added-term row
    await page.getByTestId(`btn-draft-term-paper-${stageCode}`).click();
    const litDrawer = page.getByTestId('literature-reader-drawer');
    await expect(litDrawer).toBeVisible();
    await expect(litDrawer).toContainText('Thermal Conditioning');
    await litDrawer.getByTestId('btn-close-lit-drawer').click();
    await expect(litDrawer).toBeHidden();

    // First uncheck depended-on parent stageCode & attempt release -> verify 422 dependency conflict friendly UI!
    await stageChk.uncheck();
    await expect(page.getByTestId('term-selection-summary')).toContainText('已选 3 / 共 4 项');
    await page
      .getByTestId('review-comment-input')
      .fill('核对在线抽取词项：验证悬空依赖提示后仅剔除子步骤并发版');
    await page.getByTestId('release-version-input').fill('1.0.0+import.15');
    await page.getByTestId('btn-approve-release').click();

    const depConflict = page.getByTestId('excluded-dependency-conflict-banner');
    await expect(depConflict).toBeVisible();
    await expect(depConflict).toContainText(stepCode);

    // Re-check parent stageCode, uncheck 1 leaf term (stepCode), and approve release into new version 1.0.0+import.15!
    await stageChk.check();
    await stepChk.uncheck();
    await expect(page.getByTestId('term-selection-summary')).toContainText('已选 3 / 共 4 项');
    await page.getByTestId('btn-approve-release').click();

    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.15');
    await expect(page.getByTestId('git-release-timeline')).toContainText('lfp/1.0.0+import.15');

    // Verify in Atlas that selected stageCode is published in 1.0.0+import.15 while unchecked stepCode is excluded!
    await page.getByTestId('nav-atlas').click();
    await page.getByTestId('atlas-search-input').fill(stageCode);
    await expect(page.getByTestId('atlas-tree')).toContainText('受控热调质工序');
    await page.getByTestId('atlas-search-input').fill(stepCode);
    await expect(page.getByTestId('atlas-tree')).not.toContainText('惰性气氛恒温段');
    await page.getByTestId('atlas-search-input').fill('');
  });
});
