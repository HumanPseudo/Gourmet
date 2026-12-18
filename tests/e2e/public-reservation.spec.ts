import { expect, test } from "@playwright/test";

import { loginAsAdmin } from "./helpers";

test("cliente reserva por el link público y el personal la ve como Online", async ({
  page,
}) => {
  // The app runs on America/Bogota; UTC would be a day ahead after 19:00 local.
  const tomorrow = new Date(Date.now() + 24 * 3600 * 1000).toLocaleDateString("en-CA", {
    timeZone: "America/Bogota",
  });
  const name = `E2E Reserva ${Date.now()}`;

  await page.goto("/reservar/");
  await page.fill('input[name="customer_name"]', name);
  await page.fill('input[name="customer_phone"]', "3001234567");
  await page.fill('input[name="party_size"]', "3");
  await page.fill('input[name="date"]', tomorrow);
  await page.fill('input[name="time"]', "21:15");
  await page.click('button[type="submit"]');
  await expect(page.getByTestId("reservation-done")).toContainText(name);
  await expect(page.getByTestId("reservation-done")).toContainText("21:15");

  await loginAsAdmin(page);
  await page.goto(`/pos/reservations/?date=${tomorrow}`);
  const row = page.locator("summary", { hasText: name });
  await expect(row).toContainText("Online");
  await expect(page.getByTestId("public-reservation-url")).toHaveValue(/\/reservar\//);

  await page.getByTestId("reminders-link").click();
  await expect(page.getByTestId("pending-reminders")).toContainText(name);
  await expect(
    page.locator("tr", { hasText: name }).getByRole("button", { name: /WhatsApp/ }),
  ).toBeVisible();

  // The booking created (or reused) the customer, found by phone.
  await page.goto("/pos/customers/?q=3001234567");
  await expect(page.getByTestId("customers")).toContainText("3001234567");
});
