import { test, expect } from '@playwright/test';
import { loginAsAdmin } from './helpers';

test.describe('Orders', () => {
  test.beforeEach(async ({ page }) => loginAsAdmin(page));

  test('order list shows seeded orders', async ({ page }) => {
    await page.goto('/pos/orders/');
    await expect(page.locator('h1', { hasText: 'Órdenes' })).toBeVisible();
    await expect(page.locator('a.g-btn', { hasText: /Ver|Cobrar/ }).first()).toBeVisible();
  });

  test('closed order can be reopened', async ({ page }) => {
    await page.goto('/pos/orders/');
    const closed = page.locator('.g-panel', { has: page.locator('.g-chip', { hasText: 'closed' }) });
    await closed.first().locator('a', { hasText: 'Ver' }).click();
    await page.waitForURL(/\/pos\/orders\/[0-9a-f-]+\/?$/);
    await expect(page.getByRole('button', { name: /Reabrir/ })).toBeVisible();
  });
});
