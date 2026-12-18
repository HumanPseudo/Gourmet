import { expect, test } from "@playwright/test";

import { loginAsAdmin } from "./helpers";

test("venta a crédito, aparece en cartera y se abona", async ({ page }) => {
  const phone = `311${String(Date.now()).slice(-7)}`;
  await loginAsAdmin(page);

  await page.goto("/pos/");
  const product = page.locator("button.p-prod:not([disabled])").first();
  await product.waitFor({ state: "visible", timeout: 10000 });
  await product.click();
  await page.fill('input[placeholder="Nombre del cliente"]', "Cliente Crédito");
  const [created] = await Promise.all([
    page.waitForResponse((r) => r.url().includes("/pos/create/")),
    page.click('button:has-text("Crear orden")'),
  ]);
  const order = await created.json();

  // Assign the customer and give them a credit limit.
  await page.goto(`/pos/orders/${order.id}/`);
  await page.fill('input[name="phone"]', phone);
  await page.click('button:has-text("Asignar cliente")');
  await page.getByTestId("order-customer").locator("a.g-badge").click();
  await page.fill('input[name="credit_limit"]', "500000");
  await page.click('button:has-text("Guardar cupo")');

  // Charge the order to the customer's account.
  await page.goto(`/pos/orders/${order.id}/`);
  await page.selectOption('select[name="method"]', "credit");
  await page.click('button:has-text("Cobrar")');
  await expect(page.locator("body")).toContainText("Pago registrado");

  await page.goto("/pos/accounts/");
  await expect(page.getByTestId("receivables")).toContainText("Cliente Crédito");

  await page.getByTestId("receivables").getByText("Cliente Crédito").click();
  await page.click('button:has-text("Registrar abono")');
  await expect(page.locator("body")).toContainText("Abono registrado");
  await expect(page.getByTestId("credit-balance")).toHaveText(/^\$\s?0(,00)?$/);
});
