import { expect, type Locator, type Page } from '@playwright/test';

export async function selectAtlasOption(
  page: Page,
  trigger: Locator,
  value: string,
): Promise<void> {
  await expect(trigger).toBeVisible();
  await trigger.click();
  const listbox = page.locator('[data-atlas-select-portal="true"][role="listbox"]');
  await expect(listbox).toBeVisible();
  const option = listbox.locator(
    `[role="option"][data-option-value=${JSON.stringify(value)}]`,
  );
  await expect(option).toBeVisible();
  await option.click();
  await expect(trigger).toHaveAttribute('data-value', value);
}

export async function expectAtlasValue(
  trigger: Locator,
  value: string,
): Promise<void> {
  await expect(trigger).toHaveAttribute('data-value', value);
}
