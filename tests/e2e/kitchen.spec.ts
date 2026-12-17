import { test, expect } from '@playwright/test';
import { loginAsAdmin } from './helpers';

test.describe('Kitchen display', () => {
  test.beforeEach(async ({ page }) => loginAsAdmin(page));

  test('shows seeded items grouped by status', async ({ page }) => {
    await page.goto('/pos/kitchen/');
    await expect(page.locator('h1')).toBeVisible();
    await expect(page.locator('.g-chip', { hasText: 'Recibidos' }).first()).toBeVisible();
    await expect(page.locator('.g-chip', { hasText: 'Preparando' }).first()).toBeVisible();
    await expect(page.locator('.kitchen-card').first()).toBeVisible({ timeout: 10000 });
  });
});
