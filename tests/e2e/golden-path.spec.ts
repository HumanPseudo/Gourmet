import { test, expect } from '@playwright/test';

// Release gate for the MVP: one full service cycle must work end to end.
// POS order → kitchen → full payment → non-fiscal receipt → daily close.
test.describe('MVP golden path', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/accounts/login/');
    await page.fill('input[name="username"]', 'admin@example.com');
    await page.fill('input[name="password"]', 'admin');
    await page.click('button[type="submit"]');
    await page.waitForURL(/\/$/);
  });

  test('order is sold, paid, printed and reconciled in the daily close', async ({ page, context }) => {
    const customer = `Golden ${Date.now()}`;

    // 1. Waiter takes an order from the POS (only enabled = available products).
    await page.goto('/pos/');
    const product = page.locator('button.pos-btn:not([disabled])').first();
    await product.waitFor({ state: 'visible', timeout: 10000 });
    await product.click();
    await page.waitForSelector('.cart-item');
    await page.fill('input[placeholder="Cliente (opcional)"]', customer);
    await page.click('button:has-text("Crear orden")');
    await page.waitForSelector('text=Cobrar', { timeout: 10000 });

    // 2. Kitchen receives it.
    const kitchen = await context.newPage();
    await kitchen.goto('/pos/kitchen/');
    await kitchen.waitForSelector('.kcard', { timeout: 10000 });
    await kitchen.close();

    // 3. Charge the full amount and close.
    await page.click('button:has-text("Cobrar")');
    await page.waitForSelector('text=Cobrar todo', { timeout: 5000 });
    await page.click('button:has-text("Cobrar todo")');
    await page.waitForSelector('text=Orden cerrada', { timeout: 10000 });

    // 4. Receipt is a non-fiscal sales voucher, never a fake invoice.
    const [receipt] = await Promise.all([
      context.waitForEvent('page'),
      page.click('text=Ver recibo'),
    ]);
    await receipt.waitForLoadState();
    await expect(receipt.locator('text=Comprobante de venta')).toBeVisible();
    await expect(receipt.locator('text=Documento no fiscal')).toBeVisible();
    await expect(receipt.locator('text=Factura de Venta')).toHaveCount(0);
    await receipt.close();

    // 5. Daily close shows payments by method and the sales-vs-payments check.
    await page.goto('/pos/close-report/');
    await page.waitForSelector('text=Corte de caja', { timeout: 10000 });
    await expect(page.locator('text=Pagos por medio')).toBeVisible();
    await expect(page.getByTestId('reconciliation')).toBeVisible();
    await page.fill('input[name="cash_opening"]', '0');
    await page.fill('input[name="cash_counted"]', '0');
    await page.click('button:has-text("Guardar corte")');
    await expect(page.locator('text=Corte guardado')).toBeVisible({ timeout: 10000 });
  });
});
