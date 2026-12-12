"use strict";

const vscode = require("vscode");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const cli = require("./cli");

const { workspace, window, Uri } = vscode;

async function choose(action, uri) {
  if (uri) return uri;
  const active = window.activeTextEditor?.document.uri;
  if (active?.scheme === "file" && (action === "init"
      ? /\.(ya?ml|json)$/i.test(active.fsPath) && !/^tools\.ya?ml$/i.test(path.basename(active.fsPath))
      : /^tools\.ya?ml$/i.test(path.basename(active.fsPath)))) return active;
  const result = await window.showOpenDialog({
    canSelectMany: false,
    title: action === "init" ? "Select OpenAPI specification" : "Select Kurator manifest",
    filters: { "YAML or JSON": ["yaml", "yml", "json"] },
  });
  return result?.[0];
}

function checkSaved(file) {
  const uri = Uri.file(file).toString();
  if (workspace.textDocuments.some(doc => doc.uri.toString() === uri && doc.isDirty)) {
    throw new Error("Save changes to " + path.basename(file) + " before running Kurator.");
  }
}

async function execute(action, resource, diagnostics, signal) {
  const folder = workspace.getWorkspaceFolder(resource);
  if (!workspace.isTrusted || resource.scheme !== "file" || folder?.uri.scheme !== "file") {
    throw new Error("Choose a file inside a trusted local workspace.");
  }
  const root = folder.uri.fsPath;
  const file = await cli.localFile(root, resource.fsPath);
  checkSaved(file);
  const binary = await cli.executable(workspace.getConfiguration("kurator").get("executable", "kurator"));
  const dir = path.dirname(file);
  const invoke = args => cli.run(binary, args, dir, signal);
  const requireSuccess = result => {
    if (result.code) throw new Error(result.text.slice(0, 1500) || "Kurator exited with code " + result.code);
  };
  if (action === "validate") diagnostics.delete(resource);
  if (action === "init") {
    const output = path.join(dir, "tools.yaml");
    checkSaved(output);
    // Staging beside the spec keeps source.spec relative and avoids following existing links.
    const staging = await fs.mkdtemp(path.join(dir, ".kurator-"));
    const draft = path.join(staging, "tools.yaml");
    try {
      requireSuccess(await invoke(["init", file, "--offline", "--output", draft]));
      const doc = (await cli.readManifest(root, draft)).doc;
      doc.setIn(["source", "spec"], "./" + path.basename(file));
      await fs.writeFile(output, doc.toString(), { flag: "wx" });
    } catch (error) {
      if (error.code === "EEXIST") throw new Error("tools.yaml already exists. Existing files are never replaced.");
      throw error;
    } finally {
      await fs.rm(draft, { force: true });
      await fs.rmdir(staging);
    }
    await window.showTextDocument(Uri.file(output));
    return;
  }
  const manifest = await cli.readManifest(root, file);
  checkSaved(manifest.spec);
  const args = [action, "--manifest", file, "--spec", manifest.spec];
  if (action === "validate") {
    const result = await invoke([...args, "--strict"]);
    const doc = await workspace.openTextDocument(resource);
    const problems = cli.issues(result, manifest).map(issue => {
      const range = doc.lineAt(Math.min(issue.row, doc.lineCount - 1)).range;
      const severity = issue.level === "ERROR" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning;
      const diagnostic = new vscode.Diagnostic(range, issue.message, severity);
      diagnostic.source = "Kurator";
      return diagnostic;
    });
    diagnostics.set(resource, problems);
    if (problems.length) {
      await window.showTextDocument(doc);
      await vscode.commands.executeCommand("workbench.actions.view.problems");
    } else {
      void window.showInformationMessage("Kurator strict validation passed.");
    }
    return;
  }
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), "kurator-"));
  try {
    const report = path.join(temp, "evaluation.md");
    requireSuccess(await invoke([...args, "--offline", "--report", "md", "--output", report]));
    const doc = await workspace.openTextDocument({ content: await fs.readFile(report, "utf8"), language: "markdown" });
    await window.showTextDocument(doc);
  } finally {
    await fs.rm(path.join(temp, "evaluation.md"), { force: true });
    await fs.rmdir(temp);
  }
}

function activate(context) {
  const diagnostics = vscode.languages.createDiagnosticCollection("kurator");
  context.subscriptions.push(diagnostics, workspace.onDidChangeTextDocument(event => diagnostics.delete(event.document.uri)));
  for (const action of ["init", "validate", "eval"]) {
    context.subscriptions.push(vscode.commands.registerCommand("kurator." + action, async uri => {
      try {
        if (!workspace.isTrusted) throw new Error("Kurator requires a trusted workspace.");
        const resource = await choose(action, uri);
        if (!resource) return;
        await window.withProgress({
          title: "Kurator: " + action, location: vscode.ProgressLocation.Notification, cancellable: true,
        }, async (_, token) => {
          const controller = new AbortController();
          const cancel = token.onCancellationRequested(() => controller.abort());
          try {
            await execute(action, resource, diagnostics, controller.signal);
          } finally {
            cancel.dispose();
          }
        });
      } catch (error) {
        if (error.message !== "Cancelled.") void window.showErrorMessage("Kurator: " + error.message);
      }
    }));
  }
}

module.exports = { activate };
