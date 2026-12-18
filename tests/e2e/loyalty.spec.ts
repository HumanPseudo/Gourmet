import { expect, test } from "@playwright/test";

import { loginAsAdmin } from "./helpers";

test("la orden con cliente muestra puntos y el comprobante el saldo", async ({ page }) => {
  const phone = `310${String(Date.now()).slice(-7)}`;
  await loginAsAdmin(page);

  await page.goto("/pos/");
  const product = page.locator("button.p-prod:not([disabled])").first();
  await product.waitFor({ state: "visible", timeout: 10000 });
  await product.click();
  await page.fill('input[placeholder="Nombre del cliente"]', "Cliente Puntos");
  const [created] = await Promise.all([
    page.waitForResponse((r) => r.url().includes("/pos/create/")),
    page.click('button:has-text("Crear orden")'),
  ]);
  const order = await created.json();

  await page.goto(`/pos/orders/${order.id}/`);
  await page.fill('input[name="phone"]', phone);
  await page.click('button:has-text("Asignar cliente")');
  const redeem = page.getByTestId("redeem-points");
  await expect(redeem).toContainText("0 puntos");

  // Redeeming more than the balance is refused.
  await redeem.locator('input[name="points"]').evaluate((el: HTMLInputElement) => {
    el.removeAttribute("max");
    el.value = "5";
  });
  await redeem.locator("button").click();
  await expect(page.locator("body")).toContainText("El cliente tiene 0 puntos");

  await page.goto(`/pos/orders/${order.id}/print/`);
  await expect(page.locator("body")).toContainText("saldo 0 puntos");
});
