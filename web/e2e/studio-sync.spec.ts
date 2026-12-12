import { expect, test } from "@playwright/test";

const SPEC_V1 = `openapi: 3.0.3
info: {title: Custom Pets, version: '1'}
servers: [{url: 'https://api.pets.test/v1'}]
paths:
  /pets:
    get:
      operationId: listPets
      summary: List pets
      responses: {'200': {description: ok}}
`;

const SPEC_V2 = `openapi: 3.0.3
info: {title: Custom Pets, version: '2'}
servers: [{url: 'https://api.pets.test/v1'}]
paths:
  /pets:
    get:
      operationId: listPets
      summary: List pets
      responses: {'200': {description: ok}}
  /pets/{petId}:
    get:
      operationId: getPet
      summary: Get one pet
      parameters:
        - {name: petId, in: path, required: true, schema: {type: string}}
      responses: {'200': {description: ok}}
`;

test("custom spec v1 -> v2 sync is adopted end to end", async ({ page }) => {
  await page.goto("/studio");
  await expect(page.getByText("Loading Kurator Studio workbench…")).toHaveCount(0, { timeout: 30_000 });
  await page.locator("#open-import-modal-btn").click();
  await page.locator("#import-spec-textarea").fill(SPEC_V1);
  const validated = page.waitForResponse("**/api/v1/validate");
  await page.locator("#import-submit-btn").click();

  const shell = page.locator("main.studio-shell");
  await expect(page.getByText("1 ops → 1 tools")).toBeVisible({ timeout: 15_000 });
  const { schema_tokens } = await (await validated).json();
  expect(schema_tokens).toBeGreaterThan(0);
  await expect(page.locator(".studio-content .alert-ok")).toContainText(`schema ${schema_tokens} tokens`);
  const hashV1 = await shell.getAttribute("data-spec-hash");
  expect(hashV1).toMatch(/^sha256:/);

  // Sync & Export: apply the user's own v2 spec, with a custom manifest path.
  await page.locator("#studio-tab-sync").click();
  await page.locator("#sync-v2-textarea").fill(SPEC_V2);
  await page.locator("#export-manifest-path").fill("./my apis/pets tools.yaml");
  await page.locator("#sync-apply-btn").click();

  await expect(page.locator("#stale-results-notice")).toBeVisible();
  await expect(page.getByText("2 ops → 1 tools")).toBeVisible();
  await expect.poll(() => shell.getAttribute("data-spec-hash")).not.toBe(hashV1);
  await expect(page.locator("#sync-load-v2-btn")).toHaveCount(0); // demo v2 must not be offered

  // Export uses the chosen path as ONE shell argument and says the image is not published.
  await expect(page.getByText("kurator serve --manifest './my apis/pets tools.yaml'").first()).toBeVisible();
  await expect(page.locator("#docker-unpublished-note")).toContainText("kurator:local");

  // Re-curate against the NEW spec so the new operation becomes a tool, then call it.
  await page.locator("#studio-tab-curate").click();
  await page.locator("#run-curate-btn").click();
  await expect(page.getByText("get_pet").first()).toBeVisible();

  await page.locator("#studio-tab-playground").click();
  await page.getByText("get_pet", { exact: true }).first().click();
  await page.locator("#pg-arg-pet_id").fill("pet-1");
  await page.locator("#pg-execute-btn").click();
  await expect(page.locator("#pg-error-banner")).toHaveCount(0);
  await expect(page.locator(".playground-grid")).toContainText("getPet");
});
