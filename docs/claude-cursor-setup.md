# Connecting Kurator to Claude Desktop & Cursor

Install the package (`kurator-mcp`, CLI binary `kurator`). It is **not yet published to PyPI**, so build the wheel from a checkout (`npm --prefix web ci && npm --prefix web run build && uv build`) and install it:

```bash
pipx install dist/kurator_mcp-*.whl
# or: uv tool install dist/kurator_mcp-*.whl
```

Kurator v0.2.0 enables **`--readonly` and strict validation by default** on `kurator serve`. Pass `--allow-writes` explicitly when you intentionally want MCP clients to invoke mutating tools.

## 1. Claude Desktop (`claude_desktop_config.json`)

Add an entry under `mcpServers` pointing to your `tools.yaml`:

```json
{
  "mcpServers": {
    "kurator-demo-marketplace-kz": {
      "command": "kurator",
      "args": [
        "serve",
        "--manifest",
        "/absolute/path/to/Kurator/examples/kaspi-merchant-kz/tools.yaml",
        "--transport",
        "stdio",
        "--readonly"
      ],
      "env": {
        "KASPI_MERCHANT_TOKEN": "your_token_here"
      }
    }
  }
}
```

## 2. Cursor (`.cursor/mcp.json`)

Place `.cursor/mcp.json` in your project root:

```json
{
  "mcpServers": {
    "kurator-github-dev": {
      "command": "kurator",
      "args": [
        "serve",
        "--manifest",
        "./examples/github-dev/tools.yaml",
        "--transport",
        "stdio",
        "--readonly"
      ],
      "env": {
        "GITHUB_TOKEN": "${env:GITHUB_TOKEN}"
      }
    }
  }
}
```

> **Writes**: Keep `--readonly` for safe exploration. Replace `--readonly` with `--allow-writes` only when permitting `POST`/`PUT`/`PATCH`/`DELETE` tools declared in `tools.yaml`.

## 3. Streamable HTTP Mode (Remote Agents / Docker)

Local loopback server (`127.0.0.1`):

```bash
kurator serve --manifest ./examples/github-dev/tools.yaml --transport http --host 127.0.0.1 --port 8080
```

Non-loopback bindings (such as `0.0.0.0` inside Docker) **require** `KURATOR_MCP_TOKEN`, enforcing `Authorization: Bearer <token>` on `/mcp`:

```bash
export KURATOR_MCP_TOKEN="replace-with-strong-token"
export GITHUB_TOKEN="your_github_token"
kurator serve --manifest ./examples/github-dev/tools.yaml --transport http --host 0.0.0.0 --port 8080
```

- MCP endpoint: `http://127.0.0.1:8080/mcp` (requires Bearer header when `KURATOR_MCP_TOKEN` is set)
- Health endpoint: `http://127.0.0.1:8080/health` (`{"status": "ok", "auth_required": true, ...}`)
