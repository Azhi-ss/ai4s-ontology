import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const MATERIALS_DIR = '/Users/dp/.orca/bots/ontology-workbench/materials';
const E2E_DATA_DIR = '/tmp/ontology-workbench-e2e-data';

function sha256Buffer(buf: Buffer): string {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

function sha256File(filePath: string): string {
  return sha256Buffer(fs.readFileSync(filePath));
}

test.describe.serial('Ontology Workbench End-to-End Verification (E2E-01 to E2E-05)', () => {
  test('E2E-01: Three domains load, academic atlas theme active, legacy static HTML removed & zero horizontal overflow', async ({
    page,
    request,
  }) => {
    await page.goto('/');

    // Steel (0.4)
    await expect(page.getByTestId('domain-tab-steel')).toBeVisible();
    await page.getByTestId('domain-tab-steel').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('0.4');
    await expect(page.getByTestId('atlas-tree')).toBeVisible();
    await expect(page.getByTestId('atlas-echarts-canvas').locator('canvas')).toBeVisible();

    // Aluminum (1.0.0+import.15)
    await page.getByTestId('domain-tab-alu').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.15');
    await expect(page.getByTestId('atlas-tree')).toContainText('制造对象');

    // LFP (1.0.0+import.13)
    await page.getByTestId('domain-tab-lfp').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // Verify Celadon + Antique Copper Academic Atlas theme (zero Comic styling)
    await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(244, 241, 234)');
    await expect(page.locator('body')).toHaveCSS('background-image', 'none');
    await expect(page.locator('body')).toHaveCSS('color', 'rgb(38, 59, 58)');
    await expect(page.getByTestId('nav-atlas')).toHaveCSS('background-color', 'rgb(41, 107, 104)');
    await expect(page.getByTestId('nav-atlas')).toHaveCSS('color', 'rgb(255, 255, 255)');
    await expect(page.locator('.shell-header')).toHaveCSS('border-top-width', '1px');
    const themeCheck = await page.evaluate(() => {
      const headerEl = document.querySelector('.shell-header');
      const titleEl = document.querySelector('.brand-title');
      return {
        headerShadow: headerEl ? window.getComputedStyle(headerEl).boxShadow : '',
        titleFont: titleEl ? window.getComputedStyle(titleEl).fontFamily : '',
      };
    });
    expect(themeCheck.headerShadow).not.toContain('rgb(41, 36, 61)');
    expect(themeCheck.titleFont).not.toMatch(/ui-rounded/i);

    // Search & click node with real evidence quotes (喷雾干燥 E28ec1092f3)
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('喷雾干燥');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('E28ec1092f3');
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('原文引句');
    await page.getByTestId('atlas-search-input').fill('');

    // Open domain-rules modal and verify rules text
    await page.getByTestId('btn-domain-rules').click();
    const rulesDialog = page.getByRole('dialog', { name: '领域抽取规则与提示词组装预览' });
    await expect(rulesDialog).toBeVisible();
    await expect(rulesDialog).toContainText('磷酸铁锂');
    await rulesDialog.getByRole('button', { name: '关闭' }).click();
    await expect(rulesDialog).toBeHidden();

    // Verify legacy static HTML exhibit UI link & route are removed, data-repo copies absent, materials/ SHA-256 intact
    await expect(page.getByTestId('link-original-html')).toHaveCount(0);
    for (const domainId of ['steel', 'alu', 'lfp']) {
      const removedResp = await request.get(`/api/v1/domains/${domainId}/original-html`);
      expect(removedResp.status()).toBe(404);
      expect(fs.existsSync(path.join(E2E_DATA_DIR, 'domains', domainId, 'exhibits-original'))).toBe(
        false,
      );
    }
    execFileSync('shasum', ['-a', '256', '-c', 'MANIFEST.sha256'], {
      cwd: MATERIALS_DIR,
      stdio: 'ignore',
    });

    // Verify no horizontal overflow at 1440px and 390px
    const overflowDesktop = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflowDesktop).toBe(false);

    await page.setViewportSize({ width: 390, height: 844 });
    const overflowMobile = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflowMobile).toBe(false);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test('E2E-02: 3x4 maturity matrix, seed_demo & alu.quality empty demo, click-through stage filter', async ({
    page,
  }) => {
    await page.goto('/');

    // Domain 4-stage maturity drawer
    await page.getByTestId('btn-domain-maturity-drawer').click();
    const drawer = page.getByRole('dialog', { name: '当前领域成熟度抽屉' });
    await expect(drawer).toBeVisible();
    await expect(drawer).toContainText('seed_demo');
    await drawer.getByRole('button', { name: '关闭抽屉' }).click();

    // Global 3x4 maturity matrix
    await page.getByTestId('nav-maturity').click();
    const matrix = page.getByTestId('maturity-matrix');
    await expect(matrix).toBeVisible();
    await expect(page.getByText('alu.quality=0 仅演示空态，非最终成熟度判定').first()).toBeVisible();

    const aluQualityCell = page.getByTestId('maturity-cell-alu-quality');
    await expect(aluQualityCell).toContainText('L0');
    await expect(aluQualityCell).toContainText('seed_demo');

    // Click LFP x characterize -> switches to LFP Atlas with characterize stage filter active
    await page.getByTestId('maturity-cell-lfp-characterize').click();
    await expect(page.getByTestId('domain-tab-lfp')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('stage-filter-characterize')).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await expect(page.getByTestId('atlas-tree')).toContainText('检测活动');
  });

  test('E2E-03: Three-source factual gaps drawer and ChangeProposal creation from gap & node', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('domain-tab-lfp').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    await page.getByTestId('btn-gap-drawer').click();
    const gapDrawer = page.getByTestId('gap-drawer');
    await expect(gapDrawer).toBeVisible();

    // Verify all 3 factual gap sources
    await page.getByTestId('gap-filter-candidate_or_missing_quote').click();
    await expect(gapDrawer).toContainText('candidate_or_missing_quote');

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

    // Also create a proposal directly from an Atlas node
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();
    await page.getByTestId('btn-propose-from-node').click();
    const nodePropForm = page.getByRole('dialog', { name: '发起变更提案' });
    await page.getByTestId('proposal-title-input').fill('细化喷雾干燥热风温度参数绑定');
    await page.getByTestId('proposal-rationale-input').fill('关联实测热风进出口温度字段');
    await page.getByTestId('btn-submit-proposal').click();
    await expect(nodePropForm).toBeHidden();

    // Verify proposals appear in ReviewReleaseCenter
    await page.getByTestId('nav-releases').click();
    const propList = page.getByTestId('proposal-list');
    await expect(propList).toContainText('补全 LFP 历史审计待核实条目');
    await expect(propList).toContainText('细化喷雾干燥热风温度参数绑定');
  });

  test('E2E-04: LFP V0.1 demo topic separation and Primary FreeHand Chatbot Page + Seatbelt sandbox', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByTestId('domain-tab-lfp').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // Verify V0.1 demo topic separation & degradation notice
    await page.getByTestId('nav-topics').click();
    const demoBanner = page.getByTestId('lfp-demo-banner');
    await expect(demoBanner).toBeVisible();
    await expect(demoBanner).toContainText('V0.1');
    await expect(demoBanner).toContainText('draft_for_audit');
    await expect(demoBanner).toContainText('现成资产展示');
    await expect(demoBanner).toContainText('10.3390/esa3030014');
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // From Atlas node -> "就该节点提问" jumps straight to primary nav-chat page
    await page.getByTestId('nav-atlas').click();
    await page.getByTestId('atlas-search-input').fill('喷雾干燥');
    await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();
    await page.getByTestId('btn-ask-from-node').click();

    await expect(page.getByTestId('nav-chat')).toHaveClass(/is-active/);
    await expect(page.getByTestId('agent-sandbox-status')).toContainText('沙箱已启用');
    await expect(page.getByTestId('agent-sandbox-status')).toContainText(/seatbelt/i);
    await expect(page.getByTestId('chat-session-sidebar')).toBeVisible();
    await expect(page.getByTestId('chat-main-stream')).toBeVisible();
    await expect(page.getByTestId('chat-evidence-sidebar')).toBeVisible();
    await expect(page.getByTestId('agent-chat-input')).toHaveValue(/喷雾干燥/);

    // Turn 1: Ask natural-language multi-hop path & evidence query
    await page
      .getByTestId('agent-chat-input')
      .fill('喷雾干燥到水分测定有哪些允许关系路径？引用了哪些论文依据？');
    await page.getByTestId('btn-agent-send').click();

    await expect(page.getByTestId('agent-msg-user').first()).toContainText('喷雾干燥到水分测定');
    await expect(page.getByTestId('agent-tool-trace').first()).toBeVisible();
    await page.getByTestId('agent-tool-trace').first().locator('summary').click();
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText(
      'workbench.cli query',
    );
    await expect(page.getByTestId('agent-tool-trace-details').first()).toContainText('exit 0');
    await expect(page.getByTestId('agent-answer-body').first()).toContainText('E28ec1092f3');
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('tokens');
    await expect(page.getByTestId('agent-turn-metrics').first()).toContainText('bash');
    await expect(page.getByTestId('chat-evidence-sidebar')).toContainText('1.0.0+import.13');

    // Click right-column "在图谱中定位" -> navigates to Atlas and highlights E28ec1092f3
    await page.getByTestId('btn-locate-in-atlas-E28ec1092f3').click();
    await expect(page.getByTestId('nav-atlas')).toHaveClass(/is-active/);
    await expect(page.getByTestId('atlas-detail-panel')).toContainText('喷雾干燥');

    // Return to nav-chat, verify session persisted, create new session & verify strict refusal
    await page.getByTestId('nav-chat').click();
    await expect(page.getByTestId('agent-msg-user').first()).toContainText('喷雾干燥到水分测定');
    await page.getByTestId('btn-new-session').click();
    await expect(page.getByTestId('agent-message-list')).not.toContainText('喷雾干燥到水分测定');

    await page.getByTestId('agent-chat-input').fill('暗物质超光速反应釜参数是什么？');
    await page.getByTestId('btn-agent-send').click();
    await expect(page.getByTestId('agent-msg-assistant').first()).toContainText('拒答');
  });

  test('E2E-05: Draft import, StructuralGate block & reject, subgraph_upsert release + Git tag + offline HTML render', async ({
    page,
    request,
    context,
  }, testInfo) => {
    await page.goto('/');
    await page.getByTestId('domain-tab-lfp').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // 1. Import invalid draft with inheritance cycle -> blocked by StructuralGate -> reject
    await page.getByTestId('nav-topics').click();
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
    await page.getByTestId('draft-json-input').fill(JSON.stringify(badDraftPayload, null, 2));
    await page.getByTestId('import-mode-subgraph_upsert').click();
    await page.getByTestId('btn-import-draft-json').click();
    await expect(page.getByText('前往审阅与发版')).toBeVisible();
    await page.getByText('前往审阅与发版').click();

    await expect(page.getByTestId('structural-gate-report')).toContainText('门禁拦截');
    await expect(page.getByTestId('structural-gate-report')).toContainText('R3_INHERITANCE_DAG');
    await expect(page.getByTestId('btn-approve-release')).toBeDisabled();

    // Backend API also enforces 422
    const blockedResp = await request.post(
      '/api/v1/domains/lfp/drafts/e2e-bad-cycle/release',
      { data: { new_version: '1.0.0+import.99', release_notes: 'should block' } },
    );
    expect(blockedResp.status()).toBe(422);

    // Reject bad draft with review comment
    await page.getByTestId('review-comment-input').fill('存在继承环路，驳回整改');
    await page.getByTestId('btn-reject-draft').click();
    await expect(page.getByTestId('draft-list-item-e2e-bad-cycle')).toContainText('已驳回');

    // 2. Import valid subgraph_upsert incremental draft -> preserves all 159 existing entities
    await page.getByTestId('nav-topics').click();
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
    await page.getByTestId('draft-json-input').fill(JSON.stringify(goodDraftPayload, null, 2));
    await page.getByTestId('import-mode-subgraph_upsert').click();
    await page.getByTestId('btn-import-draft-json').click();
    await expect(page.getByText('前往审阅与发版')).toBeVisible();
    await page.getByText('前往审阅与发版').click();

    await expect(page.getByTestId('structural-gate-report')).toContainText('门禁通过');
    await expect(page.getByTestId('patch-diff-viewer')).toContainText('新增 1');
    await expect(page.getByTestId('patch-diff-viewer')).toContainText('EnanoPrimary01');
    await expect(page.getByTestId('patch-diff-graph').locator('canvas')).toBeVisible();
    await expect(page.getByTestId('release-version-input')).toHaveValue('1.0.0+import.14');

    // Download draft offline HTML & verify zero external links
    const [draftDownload] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('btn-export-draft-html').click(),
    ]);
    const draftHtmlPath = testInfo.outputPath('lfp-draft-e2e-good-nano-grain.html');
    await draftDownload.saveAs(draftHtmlPath);
    const draftHtmlContent = fs.readFileSync(draftHtmlPath, 'utf-8');
    expect(draftHtmlContent).toContain('纳米一次晶粒');
    expect(draftHtmlContent).not.toMatch(/<script[^>]+src=["']https?:\/\//i);
    expect(draftHtmlContent).not.toMatch(/<link[^>]+href=["']https?:\/\//i);

    // Preview red/green Diff in AtlasCanvas & exit back to ReviewReleaseCenter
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

    // 3. Approve & Release -> creates 1.0.0+import.14 release + Git Tag lfp/1.0.0+import.14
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

    // 4. Switch between 1.0.0+import.13 and 1.0.0+import.14 in AtlasCanvas
    await page.getByTestId('nav-atlas').click();
    await page.getByTestId('atlas-search-input').fill('纳米一次晶粒');
    await expect(page.getByTestId('atlas-tree')).toContainText('纳米一次晶粒');

    await page.getByTestId('version-selector').selectOption('1.0.0+import.13');
    await expect(page.getByTestId('atlas-tree')).not.toContainText('纳米一次晶粒');

    await page.getByTestId('version-selector').selectOption('1.0.0+import.14');
    await expect(page.getByTestId('atlas-tree')).toContainText('纳米一次晶粒');

    // 5. Export offline single-file HTML & verify rendering with all external HTTP requests blocked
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
});
