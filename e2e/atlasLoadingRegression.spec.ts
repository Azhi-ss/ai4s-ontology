import { test, expect } from '@playwright/test';

test('retries Atlas chunk after a transient preload failure', async ({ page }) => {
  let aborted = false;
  await page.route('**/*AtlasCanvas-*.js', async (route) => {
    if (!aborted) {
      aborted = true;
      await route.abort('failed');
      return;
    }
    await route.continue();
  });

  await page.goto('/?tab=atlas', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(250);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('[aria-label="本体图谱与证据工作区"]')).toBeVisible({
    timeout: 15_000,
  });
  expect(aborted).toBe(true);
});
