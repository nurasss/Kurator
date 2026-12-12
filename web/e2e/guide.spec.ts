import { expect, test } from "@playwright/test";

test("bundled guide switches examples with no remote requests", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", request => {
    if (!request.url().startsWith("http://127.0.0.1:8799/")) errors.push(request.url());
  });
  await page.goto("/guide.html");
  await expect(page.locator("#ops")).toHaveText("28");
  await page.getByRole("button", { name: "Marketplace", exact: true }).click();
  await expect(page.locator("#ops")).toHaveText("24");
  await expect(page.locator("#tools")).toHaveText("7");
  await page.locator("#tool").selectOption({ index: 1 });
  await expect(page.locator("#yaml")).toContainText("steps:");
  expect(errors).toEqual([]);
});
