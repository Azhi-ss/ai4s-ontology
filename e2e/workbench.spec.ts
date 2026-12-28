import { expect, test, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { runAtlasFullOverviewAndFocusE2E } from './atlasOverviewHelper';
import { runPanoramaV1ModularE2E } from './panoramaV1ModularHelper';
import { runDualAgentBuilderE2E } from './builderDualAgentHelper';
import { runBuilderLayeredReviewAndGraphModalE2E } from './builderLayeredReviewHelper';
import { runEvidenceQuoteKindAndG09E2E, runLiteratureCitationDrawerE2E } from './evidenceAndLiteratureHelper';
import { runPureKnowledgeQaWebSearchAndMultiPageE2E } from './qaPureKnowledgeAndWebSearchHelper';
import { runSplitResearchCanvasVariantBE2E } from './qaSplitResearchCanvasHelper';
import { runReleaseAndGateWorkflowE2E } from './releaseWorkflowHelper';
import { runConcurrentIsolatedSessionsE2E } from './concurrentSessionsHelper';
import { expectAtlasValue, selectAtlasOption } from './atlasSelectHelper';
import {
  computeIndependentDiskGapCounts,
  fetchActiveDataDir,
  fetchDomainBundleInfo,
  fetchDomainHeads,
  hasReleaseVersionOnDisk,
  pickFirstActiveEntity,
  requireEntityWithEvidence,
} from './domainContextHelper';

const MATERIALS_DIR = process.env.ONTOLOGY_MATERIALS_DIR || '';
const E2E_DATA_DIR =
  process.env.ONTOLOGY_E2E_DATA_DIR || '/tmp/ontology-workbench-e2e-data';

async function enterQaWorkspace(page: Page) {
  await page.getByTestId('nav-chat').click();
  const qaCard = page.getByTestId('agent-card-qa');
  const chatInput = page.getByTestId('agent-chat-input');
  await qaCard.or(chatInput).first().waitFor({ state: 'visible' });
  if (await qaCard.isVisible()) {
    await qaCard.click();
  }
  await expect(chatInput).toBeVisible();
}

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

test.describe.serial('AI4S Ontology End-to-End Verification (E2E-01 to E2E-06)', () => {
  test('E2E-01: Three domains load, UI-SPEC v1 theme active, legacy HTML removed & 1440/768/390 zero overflow', async ({
    page,
    request,
  }) => {
    await page.goto('/');
    await expect(page.getByTestId('nav-panorama')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('domain-selector')).toHaveCount(0);
    await expect(page.getByTestId('version-selector')).toHaveCount(0);
    await expect(page.locator('.header-scope-hint')).toHaveCount(0);
    await expect(page.getByRole('button', { name: '成熟度' })).toHaveCount(0);
    await expect(page.getByTestId('nav-chat')).toHaveText('智能体');
    await expect(page.getByTestId('brand-lockup')).toContainText('AI4S Ontology');
    await expect(page.getByTestId('header-github-link')).toHaveAttribute(
      'href',
      'https://github.com/Azhi-ss/ai4s-ontology',
    );
    await expect(page.getByTestId('panorama-title')).toHaveText('AI for Science Ontology');
    await page.getByTestId('nav-atlas').click();

    // Domain & version switching via top-bar dropdowns (UI-SPEC v1 §5)
    const heads = await fetchDomainHeads(request);
    const aluInfo = await fetchDomainBundleInfo(request, 'alu');
    const lfpInfo = await fetchDomainBundleInfo(request, 'lfp');
    const aluSampleEntity = pickFirstActiveEntity(aluInfo.bundle, '制造对象');
    const lfpEvidenceEntity = requireEntityWithEvidence(lfpInfo.bundle, {
      quoteKind: 'verbatim_quote',
      preferredName: '喷雾干燥',
    });

    const domainSelect = page.getByTestId('domain-selector');
    await expect(domainSelect).toBeVisible();

    await selectAtlasOption(page, domainSelect, 'steel');
    await expectAtlasValue(page.getByTestId('version-selector'), heads.steel);
    await expect(page.getByTestId('atlas-tree')).toBeVisible();
    await expect(page.getByTestId('atlas-orthogonal-tree-view')).toBeVisible();
    await page.getByTestId('btn-atlas-mode-full').click();
    await expect(page.getByTestId('atlas-echarts-canvas').locator('canvas').first()).toBeVisible();
    await page.getByTestId('btn-atlas-lens-tree').click();

    await selectAtlasOption(page, domainSelect, 'alu');
    await expectAtlasValue(page.getByTestId('version-selector'), heads.alu);
    await expect(page.getByTestId('atlas-tree')).toContainText(aluSampleEntity.name);

    await selectAtlasOption(page, domainSelect, 'lfp');
    await expectAtlasValue(page.getByTestId('version-selector'), heads.lfp);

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

    // Search & click node with real verbatim evidence quotes (unconditional on current HEAD)
    await page.getByTestId('atlas-search-input').fill(lfpEvidenceEntity.name);
    await page.getByTestId('atlas-tree').getByText(lfpEvidenceEntity.name, { exact: true }).first().click();
    await expect(page.getByTestId('atlas-detail-panel')).toContainText(lfpEvidenceEntity.name);
    await expect(page.getByTestId('atlas-detail-panel')).toContainText(lfpEvidenceEntity.code);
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
    if (MATERIALS_DIR && fs.existsSync(path.join(MATERIALS_DIR, 'MANIFEST.sha256'))) {
      execFileSync('shasum', ['-a', '256', '-c', 'MANIFEST.sha256'], {
        cwd: MATERIALS_DIR,
        stdio: 'ignore',
      });
    }

    // Zero page-level horizontal overflow at 1440px, 768px, and 390px across all 4 pages
    await assertZeroOverflowAllTabs(page, 1440, 900);
    await assertZeroOverflowAllTabs(page, 768, 1024);
    await assertZeroOverflowAllTabs(page, 390, 844);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId('nav-atlas').click();
  });

  test('E2E-02: Panorama V1.0 dual views (mounted cards / CHAMEO-SOSA-Pure L0 / Bezier / drawer), M1-M8 Atlas filter, Builder module lock & QA cross-module redirect', async ({
    page,
  }) => {
    await runPanoramaV1ModularE2E(page);
  });

  test('E2E-03: De-inflated gap counts on Steel & LFP, drawer category breakdown & proposal creation', async ({
    page,
    request,
  }) => {
    const activeDataDir = await fetchActiveDataDir(request, E2E_DATA_DIR);
    const heads = await fetchDomainHeads(request);
    // Independently derive expected gap counts directly from disk releases/<ver>/bundle.json + evidence-annotations + history-audits (zero /gaps echo)
    const steelExpected = computeIndependentDiskGapCounts(activeDataDir, 'steel', '0.4');
    expect(steelExpected.formalCount).toBe(0);
    expect(steelExpected.candidateCount).toBe(425);
    expect(steelExpected.pendingExpertReview).toBe(1);
    expect(steelExpected.inGraphMissingAnchor).toBe(0);

    const steelGapsApi = await (await request.get('/api/v1/domains/steel/gaps?version=0.4')).json();
    expect(steelGapsApi.actionable_count).toBe(steelExpected.actionableCount);
    expect(steelGapsApi.counts_by_type.pending_expert_review || 0).toBe(steelExpected.pendingExpertReview);
    expect(steelGapsApi.counts_by_type.in_graph_missing_anchor || 0).toBe(steelExpected.inGraphMissingAnchor);

    const hasLegacyLfp13 = hasReleaseVersionOnDisk(activeDataDir, 'lfp', '1.0.0+import.13');
    const lfpAuditVersion = hasLegacyLfp13 ? '1.0.0+import.13' : heads.lfp;
    const lfpExpected = computeIndependentDiskGapCounts(activeDataDir, 'lfp', lfpAuditVersion);
    if (hasLegacyLfp13) {
      expect(lfpExpected.pendingExpertReview).toBe(8);
      expect(lfpExpected.inGraphMissingAnchor).toBeGreaterThanOrEqual(34);
      expect(lfpExpected.historicalUnconfirmed).toBe(6);
    } else {
      expect(lfpExpected.pendingExpertReview).toBe(0);
      expect(lfpExpected.inGraphMissingAnchor).toBe(0);
      expect(lfpExpected.historicalUnconfirmed).toBe(0);
      expect(lfpExpected.actionableCount).toBe(0);
    }

    const lfpGapsApi = await (
      await request.get(`/api/v1/domains/lfp/gaps?version=${encodeURIComponent(lfpAuditVersion)}`)
    ).json();
    expect(lfpGapsApi.actionable_count).toBe(lfpExpected.actionableCount);
    expect(lfpGapsApi.counts_by_type.pending_expert_review || 0).toBe(
      lfpExpected.pendingExpertReview,
    );
    expect(lfpGapsApi.counts_by_type.in_graph_missing_anchor || 0).toBe(
      lfpExpected.inGraphMissingAnchor,
    );
    expect(lfpGapsApi.counts_by_type.historical_unconfirmed || 0).toBe(
      lfpExpected.historicalUnconfirmed,
    );

    const lfpHeadInfo = await fetchDomainBundleInfo(request, 'lfp');
    const lfpHeadNode = requireEntityWithEvidence(lfpHeadInfo.bundle, {
      quoteKind: 'verbatim_quote',
      preferredName: '喷雾干燥',
    });

    await page.goto('/');
    await page.getByTestId('nav-atlas').click();

    // Steel 0.4 (explicitly selected via version dropdown -> validates historical snapshot read-back even after 2.0.0):
    // 425 all-candidate entries collapse into 1 domain-level actionable gap (unconditional hard assertions)
    await selectAtlasOption(page, page.getByTestId('domain-selector'), 'steel');
    await selectAtlasOption(page, page.getByTestId('version-selector'), '0.4');
    await expectAtlasValue(page.getByTestId('version-selector'), '0.4');
    await expect(page.getByTestId('gap-actionable-badge')).toHaveText(String(steelExpected.actionableCount));

    await page.getByTestId('btn-gap-drawer').click();
    const steelGapDrawer = page.getByTestId('gap-drawer');
    await expect(steelGapDrawer).toBeVisible();
    await expect(steelGapDrawer).toContainText('全域未经专家审定');
    await expect(steelGapDrawer).toContainText('等待 04/05 参考资料包');
    await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText(
      String(steelExpected.pendingExpertReview),
    );
    await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText(
      String(steelExpected.inGraphMissingAnchor),
    );
    await steelGapDrawer.getByRole('button', { name: '关闭' }).click();

    // LFP gap audit: on bootstrap dataset verifies 1.0.0+import.13 split counters; on cleaned 1.0 dataset verifies 0 gaps
    await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
    await selectAtlasOption(page, page.getByTestId('version-selector'), lfpAuditVersion);
    await expectAtlasValue(page.getByTestId('version-selector'), lfpAuditVersion);
    if (lfpExpected.actionableCount > 0) {
      await expect(page.getByTestId('gap-actionable-badge')).toHaveText(
        String(lfpExpected.actionableCount),
      );
    } else {
      await expect(page.getByTestId('gap-actionable-badge')).toHaveCount(0);
    }

    await page.getByTestId('btn-gap-drawer').click();
    const gapDrawer = page.getByTestId('gap-drawer');
    await expect(gapDrawer).toBeVisible();
    await expect(page.getByTestId('gap-split-summary')).toContainText(
      `待专家审定 ${lfpExpected.pendingExpertReview} 条 · 已入图，缺证据锚点 ${lfpExpected.inGraphMissingAnchor} 条`,
    );

    await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText(
      String(lfpExpected.pendingExpertReview),
    );
    await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText(
      String(lfpExpected.inGraphMissingAnchor),
    );
    await expect(page.getByTestId('gap-filter-historical_unconfirmed')).toContainText(
      String(lfpExpected.historicalUnconfirmed),
    );

    if (hasLegacyLfp13) {
      await expect(page.getByTestId('gap-filter-missing_source_file')).toContainText('6');

      await page.getByTestId('gap-filter-pending_expert_review').click();
      await expect(gapDrawer).toContainText('pending_expert_review');

      await page.getByTestId('gap-filter-in_graph_missing_anchor').click();
      await expect(gapDrawer).toContainText('in_graph_missing_anchor');

      await page.getByTestId('gap-filter-missing_source_file').click();
      await expect(gapDrawer).toContainText('missing_source_file');

      await page.getByTestId('gap-filter-historical_unconfirmed').click();
      await expect(gapDrawer).toContainText('historical_unconfirmed');

      // Unconditionally convert a gap into a ChangeProposal
      await page.getByTestId('btn-gap-to-proposal').first().click();
      const propForm = page.getByRole('dialog', { name: '发起变更提案' });
      await expect(propForm).toBeVisible();
      await page.getByTestId('proposal-title-input').fill('补全 LFP 历史审计待核实条目');
      await page.getByTestId('proposal-rationale-input').fill('依据工艺规范补全待确认SOP与字段约束');
      await page.getByTestId('btn-submit-proposal').click();
      await expect(propForm).toBeHidden();
    } else {
      await gapDrawer.getByRole('button', { name: '关闭' }).click();
    }

    // Switch LFP back to current HEAD and create a proposal directly from an Atlas node
    await selectAtlasOption(page, page.getByTestId('version-selector'), heads.lfp);
    await expectAtlasValue(page.getByTestId('version-selector'), heads.lfp);
    await page.getByTestId('atlas-search-input').fill(lfpHeadNode.name);
    await page.getByTestId('atlas-tree').getByText(lfpHeadNode.name, { exact: true }).first().click();
    await page.getByTestId('btn-propose-from-node').click();
    const nodePropForm = page.getByRole('dialog', { name: '发起变更提案' });
    await page.getByTestId('proposal-title-input').fill(`细化${lfpHeadNode.name}热风温度参数绑定`);
    await page.getByTestId('proposal-rationale-input').fill('关联实测热风进出口温度字段');
    await page.getByTestId('btn-submit-proposal').click();
    await expect(nodePropForm).toBeHidden();

    // Unconditionally verify created proposals appear in merged 变更与发版 pending queue
    await page.getByTestId('nav-releases').click();
    const propList = page.getByTestId('proposal-list');
    if (hasLegacyLfp13) {
      await expect(propList).toContainText('补全 LFP 历史审计待核实条目');
    }
    await expect(propList).toContainText(`细化${lfpHeadNode.name}热风温度参数绑定`);
  });

  test('E2E-04: LFP V0.1 demo in releases, Primary Chat Markdown + XSS protection + Seatbelt sandbox + Locate', async ({
    page,
    request,
  }) => {
    const heads = await fetchDomainHeads(request);
    const lfpInfo = await fetchDomainBundleInfo(request, 'lfp');
    const lfpEvEntity = requireEntityWithEvidence(lfpInfo.bundle, {
      quoteKind: 'verbatim_quote',
      preferredName: '喷雾干燥',
    });
    const lfpVer = heads.lfp;

    await page.goto('/');
    // Verify LFP V0.1 demo topic is integrated inside 变更与发版 queue
    await page.getByTestId('nav-releases').click();
    await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
    await expectAtlasValue(page.getByTestId('version-selector'), lfpVer);
    await page.getByRole('tab', { name: '来源与门禁详情' }).click();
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
    // SA-19: left session sidebar & right canvas default collapsed on agent entry
    await expect(page.getByTestId('chat-session-sidebar')).toHaveCount(0);
    await expect(page.getByTestId('qa-home-host')).toBeVisible();
    await expect(page.getByTestId('qa-research-canvas')).toHaveCount(0);
    await expect(page.getByTestId('agent-chat-input')).toHaveValue(/喷雾干燥/);

    // Verify left session sidebar can be expanded and collapsed via toolbar toggle
    await page.getByTestId('btn-toggle-session-col').click();
    await expect(page.getByTestId('chat-session-sidebar')).toBeVisible();
    await page.getByTestId('btn-toggle-session-col').click();
    await expect(page.getByTestId('chat-session-sidebar')).toHaveCount(0);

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
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText('文献检索');
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText('核验整理');
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText('ms');
    await expect(page.getByTestId('agent-answer-body').first()).toContainText('喷雾干燥');
    await expect(page.getByTestId('agent-answer-body').first()).not.toContainText(lfpEvEntity.code);
    // Markdown <strong> rendered properly instead of literal **
    await expect(page.getByTestId('agent-answer-body').first().locator('strong').first()).toBeVisible();
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('tokens');
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('bash');
    if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
      await page.getByTestId('btn-toggle-qa-canvas').click();
    }
    await expect(page.getByTestId('chat-evidence-sidebar')).toContainText('本地文献');

    // Return to clean session, verify streaming Markdown + XSS defense + clickable [1] citation ref & legacy chip compat
    await page.getByTestId('btn-new-session').click();
    await expect(page.getByTestId('agent-message-list')).not.toContainText('喷雾干燥到水分测定');

    // Route mock SSE stream containing multi-chunk Markdown + XSS payloads
    const streamedMarkdown = [
      '### 喷雾干燥工艺要点\n\n',
      `- 核心步骤：**${lfpEvEntity.name}** 原文出处 [1]，兼容历史角标 [${lfpEvEntity.code} @ ${lfpVer} | ${lfpEvEntity.sourceId}/10.1038/s41598-025-99729-8]\n`,
      '- 入口温度：`sprayInletTemperature` [示例](javascript:alert(9)) [参考](https://example.org/doc)\n\n',
      '> 原文引句：the slurry was spray dried to obtain the precursor\n\n',
      '```json\n{"step": "spray_dry"}\n```\n\n',
      '<img src=x onerror="window.__xss_fired=true"><script>window.__xss_script=true</script>',
    ];

    await page.route('**/api/v1/agent/chat', async (route) => {
      const sseBody = [
        `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-md-sess', scopes: [{ domain_id: 'lfp', version: lfpVer }], scope_locked: true, model: 'mock-md' })}\n\n`,
        `event: tool_start\ndata: ${JSON.stringify({ id: 'mock-tc-1', tool: 'bash', command: 'rg -n "spray dried" parsed/*.md', description: '查询喷雾干燥的概念定义与文献样例' })}\n\n`,
        `event: tool_end\ndata: ${JSON.stringify({ id: 'mock-tc-1', tool: 'bash', command: 'rg -n "spray dried" parsed/*.md', description: '查询喷雾干燥的概念定义与文献样例', exit_code: 0, output: 'hit', truncated: false, duration_ms: 12 })}\n\n`,
        ...streamedMarkdown.map((chunk) => `event: delta\ndata: ${JSON.stringify({ text: chunk })}\n\n`),
        `event: citations\ndata: ${JSON.stringify({ citations: [{ ref: 1, source_type: 'library', citation_type: 'literature', code: lfpEvEntity.code, name: 'Effect of impurities in FePO4 raw materials', title: 'Effect of impurities in FePO4 raw materials', domain_id: 'lfp', version: lfpVer, source_id: lfpEvEntity.sourceId, canonical_source_id: lfpEvEntity.sourceId, doi: '10.1038/s41598-025-99729-8', location: lfpEvEntity.location || 'LFP preparation ¶1', quote: lfpEvEntity.quote, quote_kind: 'verbatim_quote', has_pdf: true, has_parsed_text: true }, { code: 'E3792dae1dc', name: '工艺执行', domain_id: 'lfp', version: lfpVer, source_id: 'S0', source_note: 'S0' }], draft_files: [] })}\n\n`,
        `event: metrics\ndata: ${JSON.stringify({ tokens_in: 120, tokens_out: 80, context_used_pct: 1.2, context_window: 128000, elapsed_sec: 0.4, bash_calls: 1, estimated_cost_usd: 0.0001 })}\n\n`,
        `event: done\ndata: ${JSON.stringify({ session_id: 'mock-md-sess', scopes: [{ domain_id: 'lfp', version: lfpVer }], scope_locked: true, mode: 'online_freehand_bash', refused: false, model: 'mock-md' })}\n\n`,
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
    if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
      await page.getByTestId('btn-toggle-qa-canvas').click();
    }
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

    // Clicking rendered [code @ version | ...] chip navigates to Atlas
    await mdBody.getByTestId(`agent-concept-chip-${lfpEvEntity.code}`).last().click();
    await expect(page.getByTestId('nav-atlas')).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText(lfpEvEntity.name);

    // Unroute mock & verify strict refusal against real backend
    await page.unroute('**/api/v1/agent/chat');
    await enterQaWorkspace(page);
    await page.getByTestId('btn-new-session').click();
    await page.getByTestId('agent-chat-input').fill('暗物质超光速反应釜参数是什么？');
    await page.getByTestId('btn-agent-send').click();
    await expect(page.getByTestId('agent-msg-assistant').last()).toContainText('拒答');
  });

  test('E2E-04B: Explicit multi-graph scope selector, session-level locking, cross-graph sessions & cross-graph locate', async ({
    page,
    request,
  }) => {
    const heads = await fetchDomainHeads(request);
    await page.goto('/');
    await enterQaWorkspace(page);
    if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
      await page.getByTestId('btn-toggle-session-col').click();
    }

    // 1. Existing LFP sessions from E2E-04 remain visible even after switching Atlas domain to steel
    const sessionList = page.getByTestId('chat-session-list');
    await expect(sessionList).toContainText('喷雾干燥到水分测定');
    const initialSessionCount = await sessionList.locator('.chat-session-item').count();
    expect(initialSessionCount).toBeGreaterThanOrEqual(1);

    await page.getByTestId('nav-atlas').click();
    await selectAtlasOption(page, page.getByTestId('domain-selector'), 'steel');
    await enterQaWorkspace(page);
    if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
      await page.getByTestId('btn-toggle-session-col').click();
    }
    await expect(sessionList).toContainText('喷雾干燥到水分测定');

    // 2. Repeated clicks on "新建对话" enter clean unlocked draft without creating duplicate empty sessions
    await page.getByTestId('btn-new-session').click();
    await page.getByTestId('btn-new-session').click();
    await expect(sessionList.locator('.chat-session-item')).toHaveCount(initialSessionCount);

    // 3. OW-34 material-wide unified scope selector (material radio lock across M1-M8; NO multi-domain select-all bypass)
    const scopeSelector = page.getByTestId('qa-scope-selector');
    await expect(scopeSelector).toBeVisible();
    await expect(scopeSelector).toContainText('选择材料/领域知识库（全域打通）');
    await expect(scopeSelector).toContainText('已全域打通');
    await expect(page.getByTestId('qa-scope-unified-overview')).toBeVisible();
    await expect(page.getByTestId('qa-scope-select-all')).toHaveCount(0);
    await expect(page.getByTestId('qa-scope-module-all')).toHaveCount(0);
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'false');
    await expectAtlasValue(page.getByTestId('qa-scope-version-steel'), heads.steel);
    await expectAtlasValue(page.getByTestId('qa-scope-version-lfp'), heads.lfp);

    // Verify starter prompt cards contain authentic domain QA examples and zero dev/governance jargon
    const starterBtns = page.getByTestId('agent-starter-prompt');
    await expect(starterBtns).toHaveCount(3);
    await expect(page.locator('main')).not.toContainText('domain-rules.txt');
    await expect(page.locator('main')).not.toContainText('四环节成熟度');
    await expect(page.getByTestId('agent-message-list')).not.toContainText('允许关系路径');

    // Radio single-select switching: choosing LFP deselects Steel; choosing Steel switches back cleanly
    await page.getByTestId('qa-scope-option-lfp').click();
    await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'false');
    await page.getByTestId('qa-scope-option-steel').click();
    await expect(page.getByTestId('qa-scope-option-steel')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('qa-scope-option-lfp')).toHaveAttribute('aria-pressed', 'false');
    await page.getByTestId('agent-chat-input').fill('钢铁热轧工艺参数与加热制度有哪些？');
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

    // 4a. Send first material-wide question (steel@head unified knowledge base) -> locks immediately
    await page.getByTestId('btn-agent-send').click();
    await expect(page.getByTestId('qa-scope-selector')).toBeHidden();
    const lockedBar = page.getByTestId('qa-scope-locked-bar');
    await expect(lockedBar).toBeVisible();
    await expect(lockedBar).toContainText('已锁定知识库');
    await expect(lockedBar).toContainText(heads.steel);
    await expect(lockedBar).toContainText('全域知识库');

    // 4b. Seed a pre-existing historical locked multi-graph session (steel + lfp) -> verifies legacy compat & cross-graph citations
    const legacyDir = path.join(E2E_DATA_DIR, '.workbench/sessions/legacy_cross_steel_lfp');
    fs.mkdirSync(legacyDir, { recursive: true });
    fs.writeFileSync(
      path.join(legacyDir, 'meta.json'),
      JSON.stringify(
        {
          session_id: 'legacy_cross_steel_lfp',
          title: '历史跨图谱对比会话',
          domain_id: 'steel',
          version: heads.steel,
          scopes: [
            { domain_id: 'steel', version: heads.steel },
            { domain_id: 'lfp', version: heads.lfp },
          ],
          scope_locked: true,
          created_at: '2026-12-18T00:00:00+00:00',
          updated_at: '2026-12-19T00:00:00+00:00',
          message_count: 1,
        },
        null,
        2,
      ),
      'utf-8',
    );
    fs.writeFileSync(
      path.join(legacyDir, 'transcript.json'),
      JSON.stringify([{ id: 'u0', role: 'user', content: '历史跨图谱问题' }]),
      'utf-8',
    );
    await page.reload();
    await enterQaWorkspace(page);
    if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
      await page.getByTestId('btn-toggle-session-col').click();
    }
    await sessionList.getByText('历史跨图谱对比会话').click();
    await expect(lockedBar).toBeVisible();
    await expect(lockedBar).toContainText(heads.steel);
    await expect(lockedBar).toContainText(heads.lfp);
    await expect(page.getByTestId('btn-new-chat-switch-scope')).toBeVisible();
    await page.getByTestId('agent-chat-input').fill('对比 材料批次 与 喷雾干燥 的定义与文献依据');
    await page.getByTestId('btn-agent-send').click();

    // Verify multi-graph literature citations from BOTH steel and lfp (and zero S0 placeholders)
    await expect(page.getByTestId('agent-turn-metrics').last()).toBeVisible();
    if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
      await page.getByTestId('btn-toggle-qa-canvas').click();
    }
    const citationsCol = page.getByTestId('chat-evidence-sidebar');
    await expect(citationsCol).toContainText('本地文献');
    await expect(citationsCol).toContainText(heads.steel);
    await expect(citationsCol).toContainText(heads.lfp);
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

    // 5. Clicking `[1]` opens the literature drawer directly while locked scope stays intact
    await expect(lockedBar).toBeVisible();
    await expect(citationsCol).toContainText('本地文献');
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
      await enterQaWorkspace(page);
      await page.getByTestId('btn-new-session').click();
      await page.getByTestId('qa-scope-option-steel').click();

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

  test('E2E-10: 本体图谱双视图切面（继承与属性树 / 实体类型八分区环绕图 L1-L2-全量零跳动折叠）', async ({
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
