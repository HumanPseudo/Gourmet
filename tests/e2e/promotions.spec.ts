import { expect, test } from "@playwright/test";

import { loginAsAdmin } from "./helpers";

test("admin crea un cupón, el mesero lo aplica y sale en el comprobante", async ({
  page,
}) => {
  const code = `E2E${Date.now() % 1_000_000}`;
  await loginAsAdmin(page);

  // Admin creates a fixed-amount coupon.
  await page.goto("/pos/promotions/");
  await page
    .locator("details", { has: page.locator("summary", { hasText: "Nueva promoción" }) })
    .evaluate((el) => {
      (el as HTMLDetailsElement).open = true;
    });
  await page.fill('input[name="name"]', `Cupón ${code}`);
  await page.selectOption('select[name="kind"]', "amount");
  await page.fill('input[name="value"]', "1000");
  await page.fill('input[name="code"]', code);
  await page.click('button:has-text("Crear")');
  await expect(page.getByTestId("promotions")).toContainText(code);

  // Waiter opens an order in the POS.
  await page.goto("/pos/");
  const product = page.locator("button.p-prod:not([disabled])").first();
  await product.waitFor({ state: "visible", timeout: 10000 });
  await product.click();
  await page.fill('input[placeholder="Nombre del cliente"]', `Promo ${code}`);
  const [created] = await Promise.all([
    page.waitForResponse((r) => r.url().includes("/pos/create/")),
    page.click('button:has-text("Crear orden")'),
  ]);
  const order = await created.json();

  // Coupon applied on the order page; receipt shows the promotion.
  await page.goto(`/pos/orders/${order.id}/`);
  await page.fill('input[name="code"]', code.toLowerCase());
  await page.click('button:has-text("Aplicar")');
  await expect(page.getByTestId("coupon")).toContainText(`Cupón ${code}`);
  await page.goto(`/pos/orders/${order.id}/print/`);
  await expect(page.locator("body")).toContainText(`Descuento (Cupón ${code})`);
});

test("cupón 2x1: con dos unidades del mismo producto una sale gratis", async ({
  page,
}) => {
  // Coupon, not automatic, so it never touches orders of other tests.
  const code = `DOS${Date.now() % 1_000_000}`;
  await loginAsAdmin(page);

  await page.goto("/pos/promotions/");
  await page
    .locator("details", { has: page.locator("summary", { hasText: "Nueva promoción" }) })
    .evaluate((el) => {
      (el as HTMLDetailsElement).open = true;
    });
  await page.fill('input[name="name"]', `2x1 ${code}`);
  await page.selectOption('select[name="kind"]', "buy_get");
  await page.fill('input[name="value"]', "100");
  await page.fill('input[name="code"]', code);
  await page.fill('input[name="buy_qty"]', "1");
  await page.fill('input[name="get_qty"]', "1");
  await page.click('button:has-text("Crear")');
  await expect(page.getByTestId("promotions")).toContainText("lleva 1 igual gratis");

  await page.goto("/pos/");
  const product = page.locator("button.p-prod:not([disabled])").first();
  await product.waitFor({ state: "visible", timeout: 10000 });
  await product.click();
  await product.click();
  await page.fill('input[placeholder="Nombre del cliente"]', `2x1 ${code}`);
  const [created] = await Promise.all([
    page.waitForResponse((r) => r.url().includes("/pos/create/")),
    page.click('button:has-text("Crear orden")'),
  ]);
  const order = await created.json();

  await page.goto(`/pos/orders/${order.id}/`);
  await page.fill('input[name="code"]', code);
  await page.click('button:has-text("Aplicar")');
  await expect(page.getByTestId("coupon")).toContainText(`2x1 ${code}`);
  await page.goto(`/pos/orders/${order.id}/print/`);
  await expect(page.locator("body")).toContainText(`Descuento (2x1 ${code})`);
});
