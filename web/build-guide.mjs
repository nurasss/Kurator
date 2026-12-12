// The same self-contained guide ships with the wheel and as a release download.
import { readFile, writeFile } from "node:fs/promises";

const load = (name) => readFile(new URL("../site/" + name, import.meta.url), "utf8");
let html = await load("index.html");
const css = await load("style.css");
html = html.replace('<link rel="stylesheet" href="style.css">', () => `<style>${css}</style>`);
for (const file of ["samples.js", "guide.js"]) {
  const script = await load(file);
  const tag = `<script src="${file}" defer></script>`;
  if (!html.includes(tag)) throw new Error("Missing reference to " + file);
  html = html.replace(tag, "").replace("</body>", () =>
    "<script>" + script.replace(/<\/script/gi, "<\\/script") + "</script>\n</body>");
}
await writeFile(new URL("./dist/guide.html", import.meta.url), html, "utf8");
