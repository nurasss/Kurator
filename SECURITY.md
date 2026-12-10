# Security Policy

Kurator (`kurator-mcp`) connects AI agents to production and sandbox REST APIs. Security controls are enabled **by default** across manifest validation, runtime execution, HTTP transports, Web Studio, logging, and evaluation.

## Security Guarantees (`v0.2.0`)

1. **Centralized Secret Redaction (`kurator.security.redaction`)**
   - `tools.yaml` only accepts environment variable names under `auth.env` (validated against `^[A-Z][A-Z0-9_]{1,63}$`).
   - Literal secret fields (`token`, `secret`, `password`, `api_key`) are rejected at YAML parse time, and manifest strings are scanned via `contains_secret_pattern` for provider prefixes (`sk-`, `ghp_`, `AIza`, `AKIA`, `xox*`, JWTs, `Bearer ...`).
   - `SecretRedactor` scrubs secret values, `Authorization` headers, cookies, query keys, JWTs, and URL userinfo (`https://user:pass@...`) across runtime logs, Web API error handlers, LiteLLM exceptions, and eval traces.
2. **Read-Only & Strict Validation Defaults**
   - `KuratorRuntime` and `kurator serve` enforce **`readonly=True`** and **`--strict`** validation by default.
   - Mutating operations (`POST`, `PUT`, `PATCH`, `DELETE`) are hidden from `tools/list`, rejected in `call_tool` with `ReadOnlyViolationError`, and require explicit `--allow-writes` (or `readonly=False`) opt-in.
3. **Authenticated Transports & Host/Origin Validation (`KURATOR_MCP_TOKEN` & `KURATOR_STUDIO_TOKEN`)**
   - `kurator serve --transport http` refuses non-loopback binds (`0.0.0.0`) without `KURATOR_MCP_TOKEN`, protects `/mcp` via constant-time `Authorization: Bearer` validation (leaving `/health` open with `auth_required` metadata), and keeps MCP SDK DNS-rebinding `Host` & `Origin` validation active (`KURATOR_MCP_ALLOWED_HOSTS` / `KURATOR_MCP_ALLOWED_ORIGINS` for reverse proxies).
   - `kurator studio` refuses non-loopback binds without `KURATOR_STUDIO_TOKEN`, enforces `Host` (`421`) & `Origin` (`403`) validation (`KURATOR_STUDIO_ALLOWED_HOSTS` / `KURATOR_STUDIO_ALLOWED_ORIGINS`), validates SPA static paths safely against directory traversal, and gates `/api/v1/eval` live LLM mode behind `--allow-llm-eval`.
4. **SSRF Protection, DNS Rebinding IP Pinning, Redirect Blocking & Strict Manifest Hygiene**
   - `kurator.security.network` restricts remote spec ingest and upstream runtime base/step URLs to `http`/`https`, validates every resolved address against private, loopback, link-local (e.g., `169.254.169.254`), CGNAT (`100.64.0.0/10`), multicast, reserved, unspecified, IPv4-mapped/6to4/Teredo, and NAT64 prefixes, and pins outbound TCP connections to the validated IP via `SSRFGuardedSyncBackend` / `SSRFGuardedAsyncBackend` to close DNS rebinding TOCTOU windows (opt in for local sandboxes via `--allow-private-urls`).
   - HTTP redirects (`follow_redirects=False` and 3xx blocking on runtime dispatch; re-validated per hop and non-standard 3xx blocked on spec ingest up to 5 MB) prevent redirect SSRF bypasses.
   - Strict manifest validation checks `source.base_url`, required `{path_param}` mappings on every step, and `output.max_bytes` bounds (`256..1,048,576`), while runtime dispatch rejects `.` / `..` path parameters and header `\r`/`\n`/`\x00` injection.
5. **Bounded Streaming, Timeouts, Execution Budgets & Prompt-Injection Framing**
   - Upstream responses stream incrementally as **raw, undecoded bytes** (`Accept-Encoding: identity`; any `Content-Encoding` is refused) and abort immediately when exceeding `max_http_bytes` (default `1,048,576` bytes), preventing memory exhaustion.
   - Per-step (`step_timeout_seconds=15.0`) and per-tool (`tool_timeout_seconds=30.0`) timeouts plus `max_steps_per_tool` and `max_tool_calls` budgets bound resource consumption.
   - API outputs are truncated to `output.max_bytes` / `max_response_bytes` (`32768`) and framed inside a `_kurator_untrusted_data` envelope.
6. **Zero-Leakage Evaluation Isolation**
   - `kurator eval` passes only `AgentPromptView(task_id, prompt)` to execution traces and hits `OpenAPIMockEngine` unless `--base-url` is passed (which defaults to `readonly=True` unless `--allow-writes`).

## Known Issues and Fixes (0.2.1, unreleased)

| ID | Issue | Status |
| --- | --- | --- |
| SEC-01 | Spec fields were sent to the LLM unredacted | Fixed: redaction at the LLM client boundary + prompt sanitization (regression tests with canaries) |
| SEC-01 (follow-up) | The high-entropy scrub added for SEC-01 masked long operationIds with digits (e.g. `readCoreV1NamespacedPersistentVolumeClaimStatus`), so LLM curation could not reference them | Fixed: word-built identifiers are kept; random keys and digests are still masked |
| SEC-02 | Offline heuristic could return policy-excluded operations | Fixed: excluded operations never become tools; warnings when below minimum |
| SEC-02 (LLM path) | LLM curation applied no exclusion policy, so a model could expose admin/audit/DELETE operations as tools | Fixed: forbidden operationIds are listed in the prompt, a violation triggers the repair pass, and a repeated violation drops the offending tools (fail-closed, with a warning) |
| DATA-07 | `excluded` was only a warning and not enforced at runtime | Fixed: validation error in all modes; runtime fail-closed before any HTTP request |
| SEC-05 / SEC-11 | `httpx` 0.29.0 is affected by CVE-2026-142228 / CVE-2026-142229 (unbounded decompression); **no fixed release exists** (latest stable is 0.29.0) | Mitigated in Kurator (identity encoding, raw bounded reads, encoded responses refused). The dependency itself stays vulnerable; re-check on every httpx release. pip-audit/OSV version queries do not currently report these advisories, so the regression tests are the control. |
| B-04 / B-08 | Studio sync/export used demo data and a hardcoded path | Fixed |

Limits that remain by design: LLM-bound redaction is pattern-based (provider keys, JWT, Bearer, URL credentials, secret-named query parameters, long random tokens), so a secret written as plain words in a spec (for example `password: hunter2`) is **not** detected; do not put real credentials in OpenAPI documents. `output.pick` is not a confidentiality control; only local `#/` `$ref`s and JSON request bodies are supported; the curated `excluded` list is only as good as the manifest author makes it.

## Reporting a Vulnerability

Please report security issues privately rather than opening a public GitHub issue:

- **GitHub Security Advisories**: Submit a private report at [https://github.com/nurasss/Kurator/security/advisories/new](https://github.com/nurasss/Kurator/security/advisories/new).

We acknowledge vulnerability reports within 48 hours and aim to ship patches within 7 days for critical issues.
