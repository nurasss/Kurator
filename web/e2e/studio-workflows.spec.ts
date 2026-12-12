import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

async function download(page: Page, button: string, filename: string) {
  const pending = page.waitForEvent("download");
  await page.locator(button).click();
  const file = await pending;
  expect(file.suggestedFilename()).toBe(filename);
  return readFile(await file.path());
}

test.beforeEach(async ({ page }) => {
  await page.goto("/studio");
  await expect(page.locator("#tools-yaml-editor")).toBeVisible({ timeout: 30_000 });
});

test("switch demo, inspect a parameter and generate raw and limited offline tools", async ({ page }) => {
  await page.locator("#demo-switch-kaspi-merchant-kz").click();
  await page.locator("#studio-tab-ingest").click();
  await page.locator("#ingest-search-input").fill("getMerchantOrder");
  const rows = page.locator("table:visible tbody tr");
  await expect(rows).toHaveCount(1);
  await rows.first().click();
  await expect(rows.first()).toContainText("order_id (path, req)");
  await page.getByRole("button", { name: "POST", exact: true }).click();
  await expect(rows).toHaveCount(0);
  await page.locator("#ingest-search-input").clear();
  await page.getByRole("button", { name: "ALL", exact: true }).click();
  const count = await rows.count();
  expect(count).toBeGreaterThan(7);
  await page.locator("#studio-tab-curate").click();
  await page.locator("#curate-mode-raw").click();
  await page.locator("#run-curate-btn").click();
  const summary = page.locator(".workbench-right");
  await expect(summary).toContainText(`${count} ops → ${count} tools`, { timeout: 15_000 });
  await page.locator("#curate-mode-heuristic").click();
  await page.locator("#curate-max-tools-range").press("Home");
  await page.locator("#run-curate-btn").click();
  await expect(summary).toContainText(`${count} ops → 3 tools`, { timeout: 15_000 });
  await expect(summary).toContainText("VALID");
  await page.locator("#studio-tab-eval").click();
  await expect(page.locator("#download-eval-md-btn")).toHaveCount(0);
});

test("invalid drafts lose validation status, corrected edits reach downloads and Playground", async ({ page }) => {
  const editor = page.locator("#tools-yaml-editor");
  const original = await editor.inputValue();
  await editor.fill("tools: [");
  await expect(page.locator(".workbench-right")).not.toContainText("VALID");
  await expect(page.locator("#studio-tab-playground")).toBeDisabled();
  await expect(page.locator("#download-project-btn")).toBeDisabled();
  await page.locator("#validate-manifest-btn").click();
  await expect(page.locator(".studio-content .alert-error")).toBeVisible();
  const edited = original.replace("name: get_repository_context", "name: repository_check");
  expect(edited).not.toEqual(original);
  await editor.fill(edited);
  await page.locator("#validate-manifest-btn").click();
  await expect(page.locator(".studio-content .alert-ok")).toContainText("VALID");
  expect((await download(page, "#download-yaml-btn", "tools.yaml")).toString()).toEqual(edited);
  const project = await download(page, "#download-project-btn", "kurator-project.zip");
  expect(project.readUInt32LE(0)).toBe(0x04034b50);
  expect(project.includes("tools.yaml")).toBe(true);
  expect(project.includes("openapi.yaml")).toBe(true);
  await page.locator("#studio-tab-playground").click();
  await page.locator("#pg-tool-repository_check").click();
  await page.locator("#pg-execute-btn").click();
  await expect(page.locator(".playground-grid")).toContainText("GET getRepository");
  await expect(page.locator(".playground-grid")).toContainText("HTTP 200");
});

test("offline benchmark keeps the latest traces and exports across tab changes", async ({ page }) => {
  await page.locator("#studio-tab-eval").click();
  await page.locator("#eval-tasks-select").selectOption("10");
  await page.locator("#eval-runs-select").selectOption("2");
  await page.locator("#eval-mode-offline").click();
  const result = page.waitForResponse("**/api/v1/eval");
  await page.locator("#run-eval-btn").click();
  const response = await result;
  expect(response.ok()).toBe(true);
  const { markdown_report, html_report } = await response.json();
  expect(markdown_report).toContain("offline_synthetic");
  expect(html_report).toContain("<html");
  await expect(page.locator("#run-eval-btn")).toBeEnabled();
  await page.locator("#studio-tab-curate").click();
  await page.locator("#studio-tab-eval").click();
  await expect(page.locator("table:visible tbody tr")).toHaveCount(20);
  expect((await download(page, "#download-eval-md-btn", "eval-report.md")).toString()).toBe(markdown_report);
  expect((await download(page, "#download-eval-html-btn", "eval-report.html")).toString()).toBe(html_report);
});

test("previewing a demo sync preserves the active spec and exports honor path and access", async ({ page }) => {
  const shell = page.locator("main.studio-shell");
  const hash = await shell.getAttribute("data-spec-hash");
  await page.locator("#studio-tab-sync").click();
  await page.locator("#sync-load-v2-btn").click();
  await page.locator("#sync-dry-run-btn").click();
  await expect(page.getByText("Spec drift detected")).toBeVisible();
  await page.locator(".spec-diff summary").click();
  await expect(page.locator(".spec-diff ins").first()).toBeVisible();
  await expect(shell).toHaveAttribute("data-spec-hash", hash!);
  const path = "./my workspace/github tools.yaml";
  await page.locator("#export-manifest-path").fill(path);
  for (const flag of ["--readonly", "--allow-writes"]) {
    if (flag === "--allow-writes") await page.locator("#studio-readonly-toggle").click();
    for (const client of ["Claude Desktop", "Cursor"]) {
      const block = page.locator(".code-panel").filter({ hasText: client }).locator("pre");
      await expect(block).toContainText(path);
      await expect(block).toContainText(flag);
      const config = JSON.parse(await block.innerText());
      expect(config.mcpServers["kurator-github-dev"].args).toEqual([
        "serve", "--manifest", path, "--transport", "stdio", flag,
      ]);
    }
  }
});

test("builder edits a chain, tracks dependencies and restores saved projects", async ({ page }) => {
  test.setTimeout(180_000);
  await page.locator("#open-builder").click();
  await page.locator("#builder-operation").selectOption("getRepository");
  await page.locator("#builder-create").click();
  await page.locator("#builder-name").fill("custom_chain");
  await page.locator("#builder-operation").selectOption("getReposOwnerRepoTopics");
  await page.locator("#builder-add").click();
  const first = page.locator('[data-step="0"]');
  const second = page.locator('[data-step="1"]');
  await second.locator('[data-param="repo"]').fill("$result_1.name");
  await expect(second.locator(".builder-links")).toContainText("#1 $result_1.name");
  await second.locator("strong").dragTo(first.locator("strong"));
  await expect(first.locator(".badge-danger")).toContainText("$result_1.name");
  await page.locator("#yaml-undo").click();
  await expect(first.locator("strong")).toContainText("getRepository");
  await page.locator("#yaml-redo").click();
  await expect(first.locator("strong")).toContainText("getReposOwnerRepoTopics");
  await first.getByRole("button", { name: "Move down" }).click();
  await page.locator("#validate-manifest-btn").click();
  await expect(page.locator(".studio-content .alert-ok")).toContainText("VALID", { timeout: 20_000 });
  await page.locator(".local-projects summary").click();
  await page.locator("#project-name").fill("Workspace");
  await page.locator("#project-save").click();
  await expect(page.locator("#project-select")).toHaveValue("Workspace");
  const zip = await download(page, "#download-project-btn", "kurator-project.zip");
  await page.reload();
  await page.locator(".local-projects summary").click();
  await page.locator("#project-select").selectOption("Workspace");
  await page.locator("#project-open").click();
  await expect(page.locator("#tools-yaml-editor")).toHaveValue(/custom_chain/, { timeout: 20_000 });
  await page.reload();
  await page.locator(".local-projects summary").click();
  await page.locator("#project-zip").setInputFiles({
    name: "kurator-project.zip", mimeType: "application/zip", buffer: zip,
  });
  await expect(page.locator("#tools-yaml-editor")).toHaveValue(/custom_chain/, { timeout: 20_000 });
});

test("bundled Monaco offers schema completions and sends edits to the YAML draft", async ({ page }) => {
  await page.locator("#open-monaco").click();
  const editor = page.locator("#monaco-yaml .monaco-editor");
  await expect(editor).toBeVisible({ timeout: 25_000 });
  await page.locator("#yaml-suggest").click();
  await expect(editor.locator(".suggest-widget")).toContainText("source");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+Home");
  await page.keyboard.type("# updated");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /^(Text|Текст)$/ }).click();
  await expect(page.locator("#tools-yaml-editor")).toHaveValue(/^# updated/);
});
