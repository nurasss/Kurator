"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const test = require("node:test");
const cli = require("./cli");

async function fixture(t) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "Kurator & test "));
  t.after(() => fs.rm(root, { force: true, recursive: true }));
  const spec = path.join(root, "api & example.yaml");
  const manifest = path.join(root, "tools.yaml");
  await fs.writeFile(spec, [
    "openapi: 3.0.3", "info: { title: Parcels, version: '1' }",
    "servers: [{ url: 'https://api.example.com' }]", "paths:",
    "  /parcels:", "    get:", "      operationId: listParcels",
    "      summary: List parcels", "      responses:", "        '200': { description: OK }",
  ].join("\n"));
  return { root, spec, manifest };
}

test("local manifest paths and indexed validation diagnostics", async t => {
  const { root, spec, manifest } = await fixture(t);
  await fs.writeFile(manifest, "source:\n  spec: './api & example.yaml'\ntools:\n- name: one\n- name: two\n");
  const data = await cli.readManifest(root, manifest);
  assert.equal(data.spec, await fs.realpath(spec));
  const issues = cli.issues({ code: 1, text: "WARN [source.spec]: moved\nERROR [tools[1] (two).name]: duplicate" }, data);
  assert.deepEqual(issues.map(i => i.row), [1, 4]);
  assert.equal(issues[1].level, "ERROR");
  assert.equal(cli.issues({ code: 2, text: "Malformed" }, data)[0].row, 0);
});

test("reject URLs, files outside the root, and relative executable paths", async t => {
  const { root, spec, manifest } = await fixture(t);
  await fs.writeFile(manifest, "source: { spec: 'https://example.com/openapi.yaml' }");
  await assert.rejects(cli.readManifest(root, manifest), /local OpenAPI/);
  const nested = path.join(root, "nested");
  await fs.mkdir(nested);
  await assert.rejects(cli.localFile(nested, spec), /workspace folder/);
  await assert.rejects(cli.executable("./kurator"), /absolute/);
});

test("arguments with shell syntax are passed literally and exit status is preserved", async t => {
  const { root } = await fixture(t);
  const literal = "file & echo $HOME ; %USERPROFILE%";
  const result = await cli.run(process.execPath, ["-e", "console.log(process.argv[1]); process.exitCode=7", literal], root, new AbortController().signal);
  assert.deepEqual(result, { code: 7, text: literal });
});

test("real CLI generates, validates and evaluates offline", { skip: !process.env.KURATOR_TEST_CLI }, async t => {
  const { root, spec, manifest } = await fixture(t);
  const run = args => cli.run(process.env.KURATOR_TEST_CLI, args, root, new AbortController().signal);
  const init = await run(["init", spec, "--offline", "--output", manifest]);
  assert.equal(init.code, 0, init.text);
  const data = await cli.readManifest(root, manifest);
  const common = ["--manifest", manifest, "--spec", data.spec];
  const valid = await run(["validate", ...common, "--strict"]);
  assert.equal(valid.code, 0, valid.text);
  const report = path.join(root, "report.md");
  const result = await run(["eval", ...common, "--tasks", "1", "--offline", "--output", report, "--report", "md"]);
  assert.equal(result.code, 0, result.text);
  assert.match(await fs.readFile(report, "utf8"), /OFFLINE SYNTHETIC BENCHMARK/);
  await fs.writeFile(manifest, (await fs.readFile(manifest, "utf8")).replace(/spec_hash:.*/, "spec_hash: broken"));
  const invalid = await run(["validate", ...common, "--strict"]);
  assert.notEqual(invalid.code, 0);
  assert.equal(cli.issues(invalid, data)[0].row, 3, invalid.text);
});
