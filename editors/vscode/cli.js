"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const { execFile } = require("node:child_process");
const YAML = require("yaml");

async function localFile(root, file) {
  if (!path.isAbsolute(file) || !/\.(ya?ml|json)$/i.test(file)) {
    throw new Error("Select a local YAML or JSON file.");
  }
  const [base, real] = await Promise.all([fs.realpath(root), fs.realpath(file)]);
  const relative = path.relative(base, real);
  if (!relative || relative === ".." || relative.startsWith(".." + path.sep) || path.isAbsolute(relative)) {
    throw new Error("The file must be inside the same workspace folder.");
  }
  if (!(await fs.stat(real)).isFile()) throw new Error("Select a regular file.");
  return real;
}

async function readManifest(root, file) {
  const source = await fs.readFile(file, "utf8");
  const lines = new YAML.LineCounter();
  const doc = YAML.parseDocument(source, { lineCounter: lines, prettyErrors: false });
  if (doc.errors.length) throw doc.errors[0];
  const spec = doc.getIn(["source", "spec"]);
  if (typeof spec !== "string" || !spec.trim() || /^(?:[a-z]+:\/\/|[\\/]{2})/i.test(spec)) {
    throw new Error("source.spec must reference a local OpenAPI file in this workspace.");
  }
  return { spec: await localFile(root, path.resolve(path.dirname(file), spec)), doc, lines };
}

async function executable(setting) {
  const windows = process.platform === "win32";
  const name = windows ? "kurator.exe" : "kurator";
  if (setting !== "kurator") {
    if (!path.isAbsolute(setting) || (windows && !/\.exe$/i.test(setting))) {
      throw new Error("Set kurator.executable to an absolute executable path.");
    }
    return setting;
  }
  for (const folder of (process.env.PATH || "").split(path.delimiter)) {
    if (!path.isAbsolute(folder)) continue;
    const file = path.join(folder, name);
    try {
      await fs.access(file, fs.constants.X_OK);
      if ((await fs.stat(file)).isFile()) return file;
    } catch { /* Continue through PATH. */ }
  }
  throw new Error("Kurator is missing from PATH. Configure kurator.executable in User Settings.");
}

function run(binary, args, cwd, signal) {
  return new Promise((resolve, reject) => {
    execFile(binary, args, {
      cwd, signal, shell: false, windowsHide: true, timeout: 120000,
      maxBuffer: 4 * 1024 * 1024, encoding: "utf8",
      env: { ...process.env, PYTHONUTF8: "1", NO_COLOR: "1", COLUMNS: "8192" },
    }, (error, stdout, stderr) => {
      if (signal.aborted) return reject(new Error("Cancelled."));
      if (error?.killed) return reject(new Error("Kurator timed out."));
      if (error && typeof error.code !== "number") {
        return reject(new Error("Could not run Kurator (" + (error.code || "process stopped") + "). Check kurator.executable."));
      }
      resolve({ code: error?.code ?? 0, text: (stdout + "\n" + stderr).trim() });
    });
  });
}

function issues(result, manifest) {
  const found = [];
  for (const line of result.text.split(/\r?\n/)) {
    const match = /^(ERROR|WARN) (?:\[(.+?)\])?:\s*(.*)$/.exec(line);
    if (!match) continue;
    const [, level, location, message] = match;
    // Earlier CLIs rendered bracketed paths as Rich markup.
    const field = location || (/\bspec_hash\b/.test(message) ? "source.spec_hash" : undefined);
    const keys = (field || "").replace(/\s+\([^)]*\)/g, "").replace(/\[(\d+)\]/g, ".$1").split(".");
    let node;
    while (keys.length && !node) {
      node = manifest.doc.getIn(keys, true);
      keys.pop();
    }
    const row = node?.range ? manifest.lines.linePos(node.range[0]).line - 1 : 0;
    found.push({ row, level, message: field ? field + ": " + message : message });
  }
  if (result.code && !found.some(issue => issue.level === "ERROR")) {
    found.push({ row: 0, level: "ERROR", message: result.text || "Kurator validation failed." });
  }
  return found;
}

module.exports = { localFile, readManifest, executable, run, issues };
