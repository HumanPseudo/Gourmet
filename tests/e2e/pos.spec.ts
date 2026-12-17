import { test, expect } from '@playwright/test';
import { loginAsAdmin } from './helpers';

test.describe('POS terminal', () => {
  test.beforeEach(async ({ page }) => loginAsAdmin(page));

  test('adds products to the cart and creates an order', async ({ page }) => {
    await page.goto('/pos/');
    const products = page.locator('button.p-prod:not([disabled])');
    await products.first().waitFor({ state: 'visible', timeout: 10000 });
    await products.nth(0).click();
    await products.nth(1).click();
    await expect(page.getByText('2 item(s)')).toBeVisible();

    const [created] = await Promise.all([
      page.waitForResponse((r) => r.url().includes('/pos/create/')),
      page.click('button:has-text("Crear orden")'),
    ]);
    expect(created.ok()).toBeTruthy();
    const order = await created.json();
    expect(order.items).toHaveLength(2);
  });
});
