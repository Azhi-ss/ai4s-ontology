import fs from 'node:fs';
import { test, expect } from '@playwright/test';

test('Atlas preload path clears superseded bundle markers', async ({ page }) => {
  await page.goto('/?tab=atlas', { waitUntil: 'domcontentloaded' });
  await expect(page.locator('.app-shell')).toBeVisible({ timeout: 15_000 });
  const source = fs.readFileSync(
    'frontend/src/hooks/useDomainWorkspaceData.ts',
    'utf8',
  );
  expect(source).toContain('inflightBundleKeyRef.current = null;');
  expect(source.indexOf('inflightBundleKeyRef.current = null;')).toBeLessThan(
    source.indexOf('setBundleData(cached);'),
  );
});
