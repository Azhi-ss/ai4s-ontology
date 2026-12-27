import { expect, test } from '@playwright/test';
import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { fetchDomainHeads } from './domainContextHelper';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');

async function getFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address();
      if (!addr || typeof addr === 'string') {
        srv.close();
        reject(new Error('Failed to bind ephemeral port'));
        return;
      }
      const { port } = addr;
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

async function waitForHealth(baseUrl: string, timeoutMs = 20_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${baseUrl}/api/v1/health`);
      if (res.ok) return;
    } catch {
      // retry until ready
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for ${baseUrl}/api/v1/health`);
}

test.describe('AI4S Ontology Branding & Formal Auth Gate Verification', () => {
  test('Public shell brand, vector logo, favicon, GitHub URL & offline HTML title', async ({
    page,
    request,
  }) => {
    await page.goto('/');
    await expect(page).toHaveTitle('AI4S Ontology');

    // Favicon & logo static SVG assets served cleanly
    const favResp = await request.get('/favicon.svg');
    expect(favResp.status()).toBe(200);
    expect(await favResp.text()).toContain('<svg');

    const logoResp = await request.get('/logo.svg');
    expect(logoResp.status()).toBe(200);
    expect(await logoResp.text()).toContain('<svg');

    // Top bar BrandLogo + AI4S Ontology + updated GitHub URL + 4 Chinese tabs intact
    const lockup = page.getByTestId('brand-lockup');
    await expect(lockup).toBeVisible();
    await expect(lockup).toContainText('AI4S Ontology');
    await expect(lockup.locator('svg')).toBeVisible();

    await expect(page.getByTestId('header-github-link')).toHaveAttribute(
      'href',
      'https://github.com/Azhi-ss/ai4s-ontology',
    );
    await expect(page.getByTestId('nav-panorama')).toHaveText('全景');
    await expect(page.getByTestId('nav-atlas')).toHaveText('本体图谱');
    await expect(page.getByTestId('nav-chat')).toHaveText('智能体');
    await expect(page.getByTestId('nav-releases')).toContainText('变更与发版');

    // Zero old brand strings across all 4 tabs
    for (const tabId of ['nav-panorama', 'nav-atlas', 'nav-chat', 'nav-releases']) {
      await page.getByTestId(tabId).click();
      const bodyText = await page.locator('body').innerText();
      expect(bodyText).not.toContain('行业本体工作台');
      expect(bodyText).not.toContain('Ontology Workbench');
    }

    // Offline HTML export carries AI4S Ontology branding
    const heads = await fetchDomainHeads(request);
    const offlineResp = await request.get(
      `/api/v1/domains/steel/export-html?version=${encodeURIComponent(heads.steel)}`,
    );
    expect(offlineResp.status()).toBe(200);
    const offlineHtml = await offlineResp.text();
    expect(offlineHtml).toContain('AI4S Ontology · 离线图谱快照');
    expect(offlineHtml).not.toContain('行业本体工作台');
  });

  test.describe('Formal Scholarly Atlas Auth Gate (WORKBENCH_AUTH_ENABLED=true)', () => {
    let authProc: ChildProcess | null = null;
    let authBaseUrl = '';
    let authDataDir = '';

    test.beforeAll(async () => {
      const port = await getFreePort();
      authBaseUrl = `http://127.0.0.1:${port}`;
      authDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ai4s-auth-e2e-'));
      fs.mkdirSync(path.join(authDataDir, '.workbench'), { recursive: true });

      const e2eDataDir = process.env.ONTOLOGY_E2E_DATA_DIR;
      if (e2eDataDir && fs.existsSync(path.join(e2eDataDir, 'domains'))) {
        fs.symlinkSync(path.join(e2eDataDir, 'domains'), path.join(authDataDir, 'domains'));
        fs.copyFileSync(
          path.join(e2eDataDir, 'registry.json'),
          path.join(authDataDir, 'registry.json'),
        );
      }

      authProc = spawn(
        path.join(repoRoot, 'backend/.venv/bin/python'),
        ['-m', 'uvicorn', 'workbench.main:app', '--host', '127.0.0.1', '--port', String(port)],
        {
          cwd: repoRoot,
          stdio: 'ignore',
          env: {
            ...process.env,
            PYTHONPATH: path.join(repoRoot, 'backend'),
            ONTOLOGY_DATA_DIR: authDataDir,
            WORKBENCH_FRONTEND_DIST_DIR: path.join(repoRoot, 'frontend/dist'),
            WORKBENCH_AUTH_ENABLED: 'true',
            WORKBENCH_AUTH_SECRET: 'ai4s-e2e-auth-secret-key',
            WORKBENCH_ADMIN_USERNAME: 'admin',
            WORKBENCH_ADMIN_PASSWORD: 'Ai4sE2ePassword2026!',
            ONTOLOGY_LLM_OFFLINE: '1',
          },
        },
      );
      await waitForHealth(authBaseUrl);
    });

    test.afterAll(async () => {
      if (authProc && !authProc.killed) {
        authProc.kill('SIGTERM');
      }
      if (authDataDir && fs.existsSync(authDataDir)) {
        fs.rmSync(authDataDir, { recursive: true, force: true });
      }
    });

    test('Formal login screen without registration toggle, password reveal, login, account modal & logout', async ({
      page,
    }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(authBaseUrl);
      await expect(page.getByTestId('auth-gate-screen')).toBeVisible();
      await expect(page).toHaveTitle('AI4S Ontology');

      // Dignified brand header & zero registration toggle
      await expect(page.locator('#auth-brand-heading')).toHaveText('AI4S Ontology');
      await expect(page.locator('.auth-brand-subtitle')).toHaveText(
        '科学智能领域本体构建与演进平台',
      );
      const gateText = await page.getByTestId('auth-gate-screen').innerText();
      expect(gateText).not.toContain('邀请码注册');
      expect(gateText).not.toContain('行业本体工作台');

      // Auto-focus on username & zero overflow on desktop and mobile
      const activeId = await page.evaluate(() => document.activeElement?.id);
      expect(activeId).toBe('auth-username');
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth),
      ).toBe(false);

      await page.setViewportSize({ width: 390, height: 844 });
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth),
      ).toBe(false);
      await page.setViewportSize({ width: 1440, height: 900 });

      // Password reveal toggle
      const pwInput = page.locator('#auth-password');
      const toggleBtn = page.locator('.auth-password-toggle');
      await expect(pwInput).toHaveAttribute('type', 'password');
      await toggleBtn.click();
      await expect(pwInput).toHaveAttribute('type', 'text');
      await expect(toggleBtn).toHaveAttribute('aria-pressed', 'true');
      await toggleBtn.click();
      await expect(pwInput).toHaveAttribute('type', 'password');

      // Invalid login displays clean alert
      await page.fill('#auth-username', 'admin');
      await page.fill('#auth-password', 'wrong-password');
      await page.getByTestId('auth-login-submit').click();
      await expect(page.locator('.auth-error-banner[role="alert"]')).toBeVisible();

      // Valid login via Enter key -> lands in workbench with BrandLogo + Account modal
      await page.fill('#auth-password', 'Ai4sE2ePassword2026!');
      await pwInput.press('Enter');
      await expect(page.getByTestId('brand-lockup')).toBeVisible();
      await expect(page.getByTestId('panorama-view')).toBeVisible();

      // Open AccountAndTeamModal, check rebrand, then log out back to AuthGateScreen
      await page.locator('.shell-account-btn').click();
      await expect(page.locator('.account-modal-eyebrow')).toContainText('AI4S Ontology');
      await page.getByRole('button', { name: '退出登录' }).click();
      await expect(page.getByTestId('auth-gate-screen')).toBeVisible();
    });
  });
});
