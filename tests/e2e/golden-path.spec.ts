import { test, expect, type APIRequestContext, type Page } from '@playwright/test';

// Release gate for the MVP: one full service cycle must work end to end.
// UI: POS order, kitchen, receipt, daily close. Serve/pay/close state changes
// go through the same POS endpoints the UI calls.
test.describe('MVP golden path', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/accounts/login/');
    await page.fill('input[name="username"]', 'admin@example.com');
    await page.fill('input[name="password"]', 'admin');
    await page.click('button[type="submit"]');
    await page.waitForURL(/\/$/);
  });

  async function csrf(page: Page): Promise<string> {
    const cookies = await page.context().cookies();
    return cookies.find((c) => c.name === 'csrftoken')?.value ?? '';
  }

  async function post(req: APIRequestContext, token: string, url: string, data: object) {
    return req.post(url, {
      data,
      headers: { 'X-CSRFToken': token, 'Content-Type': 'application/json' },
    });
  }

  test('order is sold, served, paid, printed and reconciled', async ({ page }) => {
    const customer = `Golden ${Date.now()}`;

    // 1. Waiter takes an order from the POS (sold-out products are disabled).
    await page.goto('/pos/');
    const product = page.locator('button.p-prod:not([disabled])').first();
    await product.waitFor({ state: 'visible', timeout: 10000 });
    await product.click();
    await page.fill('input[placeholder="Nombre del cliente"]', customer);
    const [created] = await Promise.all([
      page.waitForResponse((r) => r.url().includes('/pos/create/')),
      page.click('button:has-text("Crear orden")'),
    ]);
    expect(created.ok(), await created.text()).toBeTruthy();
    const order = await created.json();
    expect(order.items.length).toBeGreaterThan(0);

    // 2. Kitchen receives it.
    await page.goto('/pos/kitchen/');
    await expect(page.locator('body')).toContainText(order.items[0].name, { timeout: 10000 });

    // 3. Items reach "served" (prep or no-prep path), then charge and close.
    const token = await csrf(page);
    for (const item of order.items) {
      for (const status of ['preparing', 'ready', 'served']) {
        await post(page.request, token, `/pos/orders/${order.id}/items/${item.id}/status/`, {
          status,
        });
      }
    }
    const pay = await post(page.request, token, `/pos/pay/${order.id}/`, {
      method: 'cash',
      amount: order.total,
    });
    expect(pay.ok(), await pay.text()).toBeTruthy();
    const close = await post(page.request, token, `/pos/close/${order.id}/`, {});
    expect(close.ok(), await close.text()).toBeTruthy();

    // 4. Receipt is a non-fiscal sales voucher, never a fake invoice.
    await page.goto(`/pos/orders/${order.id}/print/`);
    await expect(page.locator('text=Comprobante de venta')).toBeVisible();
    await expect(page.locator('text=Documento no fiscal')).toBeVisible();
    await expect(page.locator('text=Factura de Venta')).toHaveCount(0);

    // 5. Daily close shows payments by method and the sales-vs-payments check.
    await page.goto('/pos/close-report/');
    await expect(page.locator('h1:has-text("Corte de caja")')).toBeVisible();
    await expect(page.locator('text=Pagos por medio')).toBeVisible();
    await expect(page.getByTestId('reconciliation')).toBeVisible();
    await page.fill('input[name="cash_opening"]', '0');
    await page.fill('input[name="cash_counted"]', '0');
    await page.click('button:has-text("Guardar corte")');
    await expect(page.locator('text=Corte guardado')).toBeVisible({ timeout: 10000 });
  });
});
