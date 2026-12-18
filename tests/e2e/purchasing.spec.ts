import { expect, test } from "@playwright/test";

import { loginAsAdmin } from "./helpers";

test("compra a un proveedor, recibe la mercancía y sube el stock", async ({ page }) => {
  const supplier = `Proveedor E2E ${Date.now()}`;
  await loginAsAdmin(page);

  await page.goto("/pos/inventory/suppliers/");
  await page.locator("summary", { hasText: "Nuevo proveedor" }).click();
  await page.fill('input[name="name"]', supplier);
  await page.fill('input[name="phone"]', "3005556677");
  await page.click('button:has-text("Crear")');
  await expect(page.getByTestId("suppliers")).toContainText(supplier);

  await page.goto("/pos/inventory/purchases/");
  const form = page.getByTestId("new-purchase");
  if (!(await form.isVisible())) {
    await page.locator("summary", { hasText: "Nueva orden de compra" }).click();
  }
  await page.selectOption('select[name="supplier"]', { label: supplier });
  const itemSelect = page.locator('select[name="item_0"]');
  const firstItem = await itemSelect.locator("option").nth(1).getAttribute("value");
  await itemSelect.selectOption(firstItem!);
  await page.fill('input[name="qty_0"]', "5");
  await page.fill('input[name="cost_0"]', "1000");
  await page.click('button:has-text("Crear orden")');
  await expect(page.getByTestId("po-status")).toHaveText("Borrador");

  await page.click('button:has-text("Recibir mercancía")');
  await expect(page.getByTestId("po-status")).toHaveText("Recibida");
  await expect(page.locator("body")).toContainText("stock y costos actualizados");
});
