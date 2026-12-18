import { expect, test } from "@playwright/test";

import { loginAsAdmin } from "./helpers";

test("crea empleado, marca entrada y salida con PIN y aparece en la liquidación", async ({
  page,
}) => {
  const stamp = String(Date.now());
  const name = `Empleado E2E ${stamp}`;
  const pin = stamp.slice(-6);
  await loginAsAdmin(page);

  await page.goto("/pos/staff/");
  await page.locator("summary", { hasText: "Nuevo empleado" }).click();
  await page.fill('input[name="name"]', name);
  await page.fill('input[name="monthly_salary"]', "1750905");
  await page.fill('input[name="pin"]', pin);
  await page.click('button:has-text("Crear")');
  await expect(page.getByTestId("employees")).toContainText(name);

  await page.goto("/pos/clock/");
  await page.fill('input[name="pin"]', pin);
  await page.click('button:has-text("Marcar")');
  await expect(page.locator("body")).toContainText(`Entrada de ${name}`);
  await expect(page.getByTestId("working")).toContainText(name);

  await page.fill('input[name="pin"]', pin);
  await page.click('button:has-text("Marcar")');
  await expect(page.locator("body")).toContainText(`Salida de ${name}`);

  await page.goto("/pos/staff/payroll/");
  await expect(page.getByTestId("payroll")).toContainText(name);
});
