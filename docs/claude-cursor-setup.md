# Connecting Kurator to Claude Desktop & Cursor

Kurator implements the official Model Context Protocol (MCP) over both **stdio** (for local desktop clients) and **Streamable HTTP** (`/mcp`, for remote or containerized agents).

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

> **Tip**: Remove `--readonly` only when you intentionally allow the agent to execute `POST`/`PUT`/`PATCH` tools defined in `tools.yaml`.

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

## 3. Streamable HTTP Mode (Remote Agents / Docker)

Start Kurator over Streamable HTTP:

```bash
kurator serve --manifest ./examples/github-dev/tools.yaml --transport http --host 127.0.0.1 --port 8080 --readonly
```

- MCP endpoint: `http://127.0.0.1:8080/mcp`
- Health endpoint: `http://127.0.0.1:8080/health`
