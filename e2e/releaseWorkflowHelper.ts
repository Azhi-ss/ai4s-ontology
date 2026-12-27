import { expect, type BrowserContext, type APIRequestContext, type Page, type TestInfo } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { expectAtlasValue, selectAtlasOption } from './atlasSelectHelper';
import { fetchDomainBundleInfo, pickFirstActiveEntity } from './domainContextHelper';

export async function runReleaseAndGateWorkflowE2E(
  page: Page,
  request: APIRequestContext,
  context: BrowserContext,
  testInfo: TestInfo,
  e2eDataDir: string,
) {
  const lfpInfo = await fetchDomainBundleInfo(request, 'lfp');
  const headVer = lfpInfo.head_version;
  const nextVer = lfpInfo.recommended_next_version;
  const baseEntityCount = lfpInfo.bundle.entity_types.length;
  const parentEntity = pickFirstActiveEntity(lfpInfo.bundle, '一次颗粒');

  await page.goto('/');
  await page.getByTestId('nav-releases').click();
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
  await expectAtlasValue(page.getByTestId('version-selector'), headVer);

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

  await page.getByRole('tab', { name: '来源与门禁详情' }).click();
  await expect(page.getByTestId('structural-gate-report')).toContainText('门禁拦截');
  await expect(page.getByTestId('structural-gate-report')).toContainText('G05');
  await expect(page.getByTestId('btn-approve-release')).toBeDisabled();
  await expect(page.getByTestId('btn-reject-draft')).toBeDisabled();

  const blockedResp = await request.post('/api/v1/domains/lfp/drafts/e2e-bad-cycle/release', {
    data: { new_version: `${nextVer}-blocked99`, release_notes: 'should block' },
  });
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
          parent: parentEntity.code,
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

  await page.getByRole('tab', { name: '来源与门禁详情' }).click();
  await expect(page.getByTestId('structural-gate-report')).toContainText('门禁通过');
  await expect(page.getByTestId('release-version-input')).toHaveValue(nextVer);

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

  // Verify red/green diff table & AntV G6 diff graph, then preview Diff in AtlasCanvas
  await page.getByRole('tab', { name: /改动明细/ }).click();
  await expect(page.getByTestId('patch-diff-viewer')).toContainText('新增 1');
  await expect(page.getByTestId('patch-diff-viewer')).toContainText('EnanoPrimary01');
  await expect(page.getByTestId('patch-diff-graph')).toHaveAttribute('data-engine', 'antv-g6');
  await expect(page.getByTestId('patch-diff-graph').locator('canvas').first()).toBeVisible();
  await page.getByTestId('btn-preview-diff-atlas').click();
  await expect(page.getByTestId('atlas-diff-banner')).toContainText('LFP 一次颗粒细化');
  await page.getByRole('button', { name: '退出红绿 Diff 预览' }).click();
  await expect(page.getByTestId('atlas-diff-banner')).toHaveCount(0);
  await page.getByTestId('nav-releases').click();
  await page.getByTestId('draft-list-item-e2e-good-nano-grain').click();

  const detailApi = await request.get('/api/v1/domains/lfp/drafts/e2e-good-nano-grain');
  expect(detailApi.status()).toBe(200);
  const detailJson = await detailApi.json();
  expect(detailJson.merged_bundle.entity_types.length).toBe(baseEntityCount + 1);

  // 3. Approve & Release (requires mandatory review comment)
  await expect(page.getByTestId('btn-approve-release')).toBeDisabled();
  await page.getByTestId('review-comment-input').fill('核对 10.3390/ma12060842 原文无误，准予发版');
  await expect(page.getByTestId('btn-approve-release')).toBeEnabled();
  await page.getByTestId('btn-approve-release').click();

  await expectAtlasValue(page.getByTestId('version-selector'), nextVer);
  await expect(page.getByTestId('git-release-timeline')).toContainText(`lfp/${nextVer}`);
  await expect(page.getByTestId('git-release-timeline')).toContainText('draft:e2e-good-nano-grain');

  const releaseDir = path.join(e2eDataDir, `domains/lfp/releases/${nextVer}`);
  for (const fileName of [
    'bundle.json',
    'ontology.json',
    'domain-rules.txt',
    'atlas.html',
    'manifest.json',
  ]) {
    expect(fs.existsSync(path.join(releaseDir, fileName))).toBe(true);
  }

  const gitTagOut = execFileSync('git', ['-C', e2eDataDir, 'tag', '-l', `lfp/${nextVer}`], {
    encoding: 'utf-8',
  }).trim();
  expect(gitTagOut).toBe(`lfp/${nextVer}`);

  // 4. Switch versions in AtlasCanvas & export offline single-file HTML
  await page.getByTestId('nav-atlas').click();
  await page.getByTestId('atlas-search-input').fill('纳米一次晶粒');
  await expect(page.getByTestId('atlas-tree')).toContainText('纳米一次晶粒');

  await selectAtlasOption(page, page.getByTestId('version-selector'), headVer);
  await expect(page.getByTestId('atlas-tree')).not.toContainText('纳米一次晶粒');

  await selectAtlasOption(page, page.getByTestId('version-selector'), nextVer);
  await expect(page.getByTestId('atlas-tree')).toContainText('纳米一次晶粒');

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('btn-export-offline-html').click(),
  ]);
  const offlineHtmlPath = testInfo.outputPath(`lfp-${nextVer}-atlas.html`);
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
  await expect(offlinePage.locator('header')).toContainText(nextVer);
  await expect(offlinePage.locator('#chart canvas')).toBeVisible();
  await offlinePage.locator('#search-input').fill('纳米一次晶粒');
  await offlinePage.locator('#catalog-list button').first().click();
  await expect(offlinePage.locator('#inspector-body')).toContainText('纳米一次晶粒');
  await expect(offlinePage.locator('#inspector-body')).toContainText('EnanoPrimary01');
  expect(pageErrors).toEqual([]);
  await offlineContext.close();
}
