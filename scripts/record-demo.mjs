// Run node scripts/record-demo.mjs after building Studio and installing Playwright Chromium.
// Requires ffmpeg on PATH or FFMPEG set to the executable. No external API keys needed.
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as pause } from "node:timers/promises";

const root = fileURLToPath(new URL("../", import.meta.url));
const { chromium } = createRequire(join(root, "web/package.json"))("@playwright/test");
const base = "http://127.0.0.1:8818";
const output = join(root, "docs/demo");
const env = { ...process.env };
delete env.KURATOR_STUDIO_TOKEN;

async function capture(dir) {
  const python = join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const server = spawn(python, ["-m", "kurator.cli", "studio", "--host", "127.0.0.1", "--port", "8818"],
    { cwd: root, env, stdio: "inherit", windowsHide: true });
  let browser;
  try {
    for (let i = 0; i < 480; i++) {
      if (server.exitCode !== null) throw Error("Studio failed to start");
      const health = await fetch(base + "/api/v1/health").catch(() => null);
      if (health?.ok) break;
      await pause(500);
    }
    browser = await chromium.launch({ args: ["--disable-gpu"] });
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, locale: "en-US" });
    page.setDefaultTimeout(90000);
    await page.route("**/*", route =>
      route.request().url().startsWith(base + "/") ? route.continue() : route.abort());
    await page.goto(base + "/studio");
    const at = selector => page.locator(selector);
    const click = async selector => {
      await at(selector).hover();
      await pause(250);
      await at(selector).click();
    };
    await at("#tools-yaml-editor").waitFor();
    // Preload the lazy editor so a cold import is not part of the demo.
    await at("#open-monaco").click();
    await at("#monaco-yaml .view-lines").waitFor();
    await at("#studio-tab-ingest").click();
    await at("#ingest-search-input").waitFor();
    await page.evaluate(() => document.fonts.ready);
    const cdp = await page.context().newCDPSession(page);
    const frames = [];
    let last = -Infinity;
    cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
      void cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
      const time = metadata.timestamp;
      if (time - last < 0.09) return;
      const file = `frame-${frames.length}.png`;
      writeFileSync(join(dir, file), Buffer.from(data, "base64"));
      frames.push({ file, time });
      last = time;
    });
    await cdp.send("Page.startScreencast", { format: "png", everyNthFrame: 1 });
    await pause(1600);
    await at("#ingest-search-input").pressSequentially("getRepository", { delay: 105 });
    await at("table:visible tbody tr").first().click();
    await pause(1450);
    await click("#studio-tab-curate");
    await pause(1400);
    await click("#open-builder");
    await at("#builder-operation").waitFor();
    await pause(1750);
    if (!(await at("#monaco-yaml").isVisible())) await click("#open-monaco");
    await at("#monaco-yaml .view-lines").waitFor();
    await pause(1600);
    await click("#validate-manifest-btn");
    await at(".studio-content .alert-ok").filter({ hasText: "VALID" }).waitFor();
    await pause(1250);
    await click("#studio-tab-playground");
    await click("#pg-tool-get_repository_context");
    await pause(1200);
    await click("#pg-execute-btn");
    await at(".playground-grid").filter({ hasText: "HTTP 200" }).waitFor();
    await pause(1800);
    await cdp.send("Page.stopScreencast");
    if (!frames.length) throw Error("No Chromium frames");
    // Retain real screen timings while shortening possible stalls on loaded CI machines.
    const timeline = frames.map(({ file, time }, index) => {
      const next = frames[index + 1]?.time ?? time + 2;
      return `file '${file}'\nduration ${Math.min(next - time, 2).toFixed(3)}`;
    });
    writeFileSync(join(dir, "timeline.txt"), timeline.join("\n") + `\nfile '${frames.at(-1).file}'\n`);
    console.log(`Captured ${frames.length} frames in ${dir}`);
  } finally {
    await browser?.close();
    server.kill();
  }
}

function encode(dir) {
  mkdirSync(output, { recursive: true });
  const ffmpeg = (...args) => execFileSync(process.env.FFMPEG || "ffmpeg",
    ["-hide_banner", "-loglevel", "error", "-y", "-threads", "2", "-filter_threads", "1",
     "-f", "concat", "-i", "timeline.txt", ...args], { cwd: dir, stdio: "inherit", windowsHide: true });
  // Keep the Studio workspace in frame, excluding the global navigation bar and margins.
  const crop = "crop=1248:896:96:64";
  ffmpeg("-vf", `${crop},fps=10,format=yuv420p`, "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
    "-crf", "18", "-movflags", "+faststart", join(output, "studio.mp4"));
  const resize = `${crop},scale=960:-2:flags=lanczos`;
  ffmpeg("-vf", `${resize},palettegen=max_colors=160`, "-frames:v", "1", "palette.png");
  ffmpeg("-i", "palette.png", "-filter_complex_threads", "1", "-filter_complex",
    `[0:v]${resize},fps=6[a];[a][1:v]paletteuse=dither=none:diff_mode=rectangle`,
    "-loop", "0", join(output, "studio.gif"));
}

const dir = process.argv[2] || mkdtempSync(join(tmpdir(), "kurator-studio-"));
console.log(dir);
if (!process.argv[2]) await capture(dir);
encode(dir);
