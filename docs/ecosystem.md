# Standalone MCP projects

Use a trusted local OpenAPI file and a reviewed manifest. Catalog operations and project generation validate coverage and the recorded specification hash before writing a new directory. They copy the full specification including examples, so remove confidential data before sharing a bundle.

## Find and reuse a manifest

```sh
kurator ecosystem catalog search github
kurator ecosystem catalog export github-dev ./github
kurator ecosystem catalog add my-github --root ./catalog -m ./github/tools.yaml
kurator ecosystem catalog search repository --root ./catalog
kurator ecosystem catalog export my-github ./copy --root ./catalog
```

The default catalog contains packaged examples. A private catalog has one directory per entry with its own `tools.yaml` and `openapi.yaml`. Search matches API and tool descriptions as well as names. It prints JSON. Existing destinations are never overwritten.

## Build and connect

```sh
kurator ecosystem generate ./project --name github-tools -m ./github/tools.yaml
python -m pip install ./project
kurator ecosystem config github-tools --client codex
github-tools
```

Install Python 3.11 or later and make the installed executable available on the client's PATH. The package requires `kurator-mcp>=0.5,<2`, which can also be installed from a local Kurator wheel first. The project includes configuration fragments for Codex, VS Code and Claude Desktop. Merge the matching fragment into your client settings. Supply the manifest's authentication environment variable to the launched process, e.g. `GITHUB_TOKEN` for this example. The generated server uses read-only stdio. For direct development use `kurator ecosystem serve -m ./github/tools.yaml`.

```sh
docker build -t github-tools ./project
docker run --rm -i -e GITHUB_TOKEN github-tools
```

Before PyPI publication, supply `--wheel path/to/kurator_mcp-X.Y.Z-py3-none-any.whl` to `generate` with a verified wheel matching the running CLI. This copies the wheel into your project and includes it in the generated installation and Docker commands. Without this flag Docker needs a package index containing Kurator. Keep secrets outside the build directory.

## OAuth and caching

This host serves one trusted principal per process over stdio and calls HTTPS APIs. To use upstream OAuth client credentials with a bearer or unauthenticated manifest, supply these environment variables to the server process.

| Variable | Value |
| --- | --- |
| `KURATOR_OAUTH_TOKEN_URL` | HTTPS token endpoint enabling the flow |
| `KURATOR_OAUTH_API_BASE` | Trusted resource API URL, exactly matching `source.base_url` |
| `KURATOR_OAUTH_CLIENT_ID` | Client ID |
| `KURATOR_OAUTH_CLIENT_SECRET` | Client secret from your secret manager |
| `KURATOR_OAUTH_SCOPE` | Optional space-separated scopes |

The client uses HTTP Basic authentication and requests a fresh bearer token shortly before expiry on the next call. A token with no expiry is used for a single request. Token and API URLs must omit user information, queries and fragments. OAuth here authenticates upstream API requests only.

Set `KURATOR_CACHE_TTL` to 1–3600 seconds to enable a process-local GET cache. The default is zero. Entries are keyed by URL and request headers including authentication. Only successful HTTP 200 bodies up to 128 KiB qualify. At most 64 entries are kept. Responses with cookies, private, no-store or no-cache directives are skipped. Use this option only for data that can tolerate staleness.

Set `KURATOR_METRICS=1` to print aggregate JSON counts for requests, upstream API requests, cache hits and errors on shutdown to stderr. The stdio protocol retains stdout. The Python `project_runtime(bundle, metrics)` async context manager exposes the same counters live via a supplied `Metrics()` instance.
