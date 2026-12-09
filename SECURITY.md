# Security Policy

Kurator connects AI agents to production and sandbox REST APIs. Security controls are enforced by default across manifest validation, runtime execution, logging, and evaluation.

## Security Guarantees

1. **Zero secrets in manifests, logs, or eval reports**
   - `tools.yaml` only accepts environment variable names under `auth.env` (validated against `^[A-Z][A-Z0-9_]{1,63}$`).
   - Literal secret fields (`token`, `secret`, `password`, `api_key`) are rejected at YAML parse time, and manifest contents are scanned for common key prefixes (`sk-`, `ghp_`, `AIza`, `Bearer ...`).
   - `SecretRedactor` scrubs secret values, `Authorization` headers, API keys, and query parameters from `stderr` structured logs, error messages, and `eval` traces.
2. **Strict `--readonly` mode**
   - Passing `--readonly` to `kurator serve` filters mutating tools from `tools/list` AND enforces `ReadOnlyViolationError` in `call_tool` and per-step HTTP method dispatch (`POST`, `PUT`, `PATCH`, `DELETE`).
3. **Explicit allowlist via `excluded`**
   - OpenAPI operations without an explicit tool are unreachable to agents. Unused or destructive operations are listed explicitly in `excluded` and verified with `kurator validate --strict`.
4. **Pre-dispatch input validation & path safety**
   - Every tool argument object is validated against its JSON Schema (`additionalProperties: false`) *before* any HTTP request is constructed.
   - Path parameters are strictly URL-encoded (`quote(..., safe="")`) to prevent path traversal (`../`).
5. **Untrusted API response framing (Prompt-Injection Defense)**
   - Upstream API responses are bounded by `max_bytes` (default `32768`) and wrapped in a `_kurator_untrusted_data` envelope signaling to MCP clients that returned text is untrusted external data.
6. **LLM & Eval data isolation**
   - Only sanitized structural OpenAPI metadata (never auth secrets or production API responses) is sent during LLM curation.
   - `kurator eval` executes against the built-in `OpenAPIMockTransport` unless an explicit sandbox `--base-url` is provided.

## Reporting a Vulnerability

Please report security issues privately rather than opening a public GitHub issue:

- **GitHub Security Advisories**: Submit a private report at [https://github.com/nurasss/Kurator/security/advisories/new](https://github.com/nurasss/Kurator/security/advisories/new).

We acknowledge vulnerability reports within 48 hours and aim to ship patches within 7 days for critical issues.
