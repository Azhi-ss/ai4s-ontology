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
  test('E2E-01: Three domains load, evidence & domain-rules inspectable, original HTML SHA-256 immutable, zero horizontal overflow', async ({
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

    // Verify original-html endpoint returns HTTP 200 and exact byte-for-byte SHA-256 parity
    const originalTargets: Array<[string, string]> = [
      ['steel', path.join(MATERIALS_DIR, 'yongxin-03/钢铁工艺本体/钢铁本体结构关系图.html')],
      ['alu', path.join(MATERIALS_DIR, 'yongxin-03/铝合金工艺本体/导出包/本体展示.html')],
      ['lfp', path.join(MATERIALS_DIR, 'yongxin-03/磷酸铁锂工艺本体/导出包/本体展示.html')],
    ];
    for (const [domainId, srcFile] of originalTargets) {
      const resp = await request.get(`/api/v1/domains/${domainId}/original-html`);
      expect(resp.status()).toBe(200);
      const bodyBuf = await resp.body();
      expect(sha256Buffer(bodyBuf)).toBe(sha256File(srcFile));
    }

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

  test('E2E-04: LFP V0.1 demo topic separation and multi-hop path walk + FTS5 search + citation-bound QA', async ({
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
    // Published version selector remains 1.0.0+import.13
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.13');

    // Open QA Drawer -> multi-hop path walk:
    // 1) 工序 -> 工艺执行 -> 批次 -> 检测活动
    await page.getByTestId('btn-qa-drawer').click();
    const qaDrawer = page.getByTestId('qa-drawer');
    await expect(qaDrawer).toBeVisible();

    await page.getByTestId('qa-tab-paths').click();
    await page.getByTestId('qa-start-input').fill('喷雾干燥');
    await page.getByTestId('qa-target-input').fill('检测活动');
    await page.getByTestId('btn-run-path-walk').click();
    const pathsResult = page.getByTestId('qa-paths-result');
    await expect(pathsResult).toContainText('喷雾干燥');
    await expect(pathsResult).toContainText('检测活动');

    // 2) 工序 -> 检测结果 -> 指标 (水分)
    await page.getByTestId('qa-target-input').fill('水分');
    await page.getByTestId('btn-run-path-walk').click();
    await expect(pathsResult).toContainText('检测结果');
    await expect(pathsResult).toContainText('水分');

    // FTS5 search by DOI & CJK quote
    await page.getByTestId('qa-tab-search').click();
    await page.getByTestId('qa-search-input').fill('10.3390/esa3030014');
    await page.getByTestId('btn-run-qa-search').click();
    await expect(page.getByTestId('qa-search-result')).toContainText('喷雾干燥');

    // Citation-bound TBox QA: grounded answer & strict refusal
    await page.getByTestId('qa-tab-ask').click();
    await page.getByTestId('qa-ask-input').fill('喷雾干燥在10.3390/esa3030014中有什么依据？');
    await page.getByTestId('btn-run-qa-ask').click();
    const askResult = page.getByTestId('qa-ask-result');
    await expect(askResult).toContainText('有据作答');
    await expect(askResult).toContainText('E28ec1092f3');
    await expect(askResult).toContainText('1.0.0+import.13');

    await page.getByTestId('qa-ask-input').fill('暗物质超光速反应釜参数是什么？');
    await page.getByTestId('btn-run-qa-ask').click();
    await expect(askResult).toContainText('拒答');
    await qaDrawer.getByRole('button', { name: '关闭抽屉' }).click();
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
    await expect(page.getByTestId('release-version-input')).toHaveValue('1.0.0+import.14');

    // Verify subgraph_upsert preserved all 159 baseline entities (159 + 1 = 160)
    const detailApi = await request.get('/api/v1/domains/lfp/drafts/e2e-good-nano-grain');
    expect(detailApi.status()).toBe(200);
    const detailJson = await detailApi.json();
    expect(detailJson.merged_bundle.entity_types.length).toBe(160);

    // 3. Approve & Release -> creates 1.0.0+import.14 release + Git Tag lfp/1.0.0+import.14
    await page.getByTestId('btn-approve-release').click();
    await expect(page.getByTestId('version-selector')).toHaveValue('1.0.0+import.14');
    await expect(page.getByTestId('git-release-timeline')).toContainText('lfp/1.0.0+import.14');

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
