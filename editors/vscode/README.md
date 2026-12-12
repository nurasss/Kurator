# Kurator for VS Code

Use the Kurator CLI to turn an OpenAPI file into MCP tools and check the result locally.

## Setup

Install Kurator in your Python environment. In VS Code User Settings, set
`kurator.executable` to the absolute path of the installed CLI, e.g.
`C:\project\.venv\Scripts\kurator.exe` on Windows or
`/home/me/project/.venv/bin/kurator` on Linux. The default searches PATH for
`kurator`. The extension runs the executable directly without a shell.

Open a trusted folder containing the specification. Save edits before running a
command. Run these commands from the Command Palette or the Explorer context menu.

- **Kurator: Generate tools.yaml Offline** creates a sibling manifest from a local
  OpenAPI YAML or JSON file. It will never overwrite an existing manifest.
- **Kurator: Validate Manifest Strictly** checks a saved manifest with
  `kurator validate --strict`. Inspect diagnostics in Problems. Edit the file to
  clear previous results and run the command again to refresh them.
- **Kurator: Run Offline Evaluation** runs the deterministic router against the
  built-in mock and opens the report in an unsaved Markdown document. Use Save As
  to keep the report.

The manifest and its local `source.spec` must resolve inside the same workspace
folder. Remote specifications and virtual workspaces are unsupported. No model
credentials are needed. Commands time out after two minutes.

## Build and install

From this directory, run `npm ci`, `npm test`, then `npm run package`.
The package script fetches the pinned VS Code packaging tool from npm.
Use **Extensions: Install from VSIX** in VS Code to install the resulting file.
To include a real CLI smoke test in `npm test`, set `KURATOR_TEST_CLI` to its
absolute executable path. All smoke test inputs and outputs are temporary.
