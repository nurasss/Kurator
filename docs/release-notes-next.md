# Release notes — DRAFT (no version number assigned; see DEC-01)

> Draft assembled from `CHANGELOG.md` `[Unreleased]`. Nothing here is published: `kurator-mcp` is not on PyPI and no image is on GHCR.
> The release number, date and the final wording are the owner's decision.

## Highlights
- **Secrets no longer reach LLM providers.** All outgoing curation messages (including repair prompts) are redacted at the client boundary and prompt fields are sanitized.
- **`excluded` is enforced.** Validation fails when a tool calls an excluded operation, the runtime refuses it before any HTTP request, and such tools are not advertised in `tools/list`. Offline and LLM curation never emit policy-excluded operations.
- **Response-size limits cannot be bypassed by compression.** Runtime and URL ingest request identity encoding, read raw bytes and refuse encoded responses.
- **Studio sync/export fixes.** "Apply Sync" adopts your own new spec; exports honour the chosen manifest path; the Docker command uses a locally built image.
- **CI hardening.** Actions pinned by SHA, Docker base images by digest, Dependabot, dependency audit, Python 3.11/3.12 matrix, browser e2e.

## Behaviour changes — read before upgrading
| Change | Before | Now | Action |
| --- | --- | --- | --- |
| **B-09 / DATA-06** missing required value in `map` | The parameter was silently omitted and the request was sent (a later mutating step could run with an incomplete body) | The call fails **before any HTTP request** with a tool-input error; `kurator validate` warns about unmapped required parameters | Declare the matching tool input as `required: true` or map a constant |
| **B-03 compressed responses** | httpx decoded `Content-Encoding` before limits applied (CVE-2026-142228 / -142229) | Requests send `Accept-Encoding: identity`; a response that still declares `Content-Encoding` is **refused** (runtime: `ExternalServiceError`; spec URL ingest: `SpecParseError`) | Upstreams that compress regardless of the header will fail; serve uncompressed or fetch the spec to a file |
| **LLM policy (SEC-02)** | LLM curation could include admin/debug/DELETE operations | Forbidden operationIds are listed in the prompt; a violation triggers the repair pass, a repeated violation drops those tools with a warning in `stats["warnings"]` | Policy-forbidden operations can still be added to `tools.yaml` by hand |
| **B-11 / FR-10 error classification** | Different error shapes in CLI and API; any provider key satisfied the LLM key check | Stable `error_type` in CLI output (`Error [type] (exit N)`) and in API error bodies next to `exit_code`; model priority `--model` → `KURATOR_MODEL` → default; the **selected provider's** key is required | Scripts parsing CLI error text may need updating; exit codes and HTTP codes are unchanged |
| **Strict `spec_hash`** | Empty `source.spec_hash` passed | `--strict` rejects it | Run `kurator sync` / `kurator init` to record the hash |
| **Hidden tools** | Tools calling excluded operations appeared in `tools/list` and failed on call | Not advertised (still refuse calls) | None |
| **Export** | Docker command used an unpublished `ghcr.io/...:latest` | Local `kurator:local` plus a `docker build` line | Build the image from a checkout |

## Known limitations
- **httpx 0.29.0 stays vulnerable** (CVE-2026-142228 / CVE-2026-142229); no fixed stable release exists. Kurator mitigates it in its own code paths; other httpx users in the process (for example litellm) are not covered. Scanners do not report these advisories yet.
- **Docker image and container smoke have not been verified** in this work (daemon not running; see the readiness report).
- No live-LLM benchmark exists: all evals in the repository are deterministic `offline_synthetic` runs. Claude Desktop / Cursor GUI clients are untested.
- OpenAPI subset: local `#/` refs and JSON request bodies only (no multipart, no external refs). `output.pick` is not a confidentiality control.
- The load baseline is a single local 2-minute measurement, not an SLO (DEC-06 open).
- Verified on CPython 3.11, 3.12 and 3.14 (Windows). Linux/macOS runs happen only in CI, which has not been executed.
- Studio e2e covers one scenario (sync/export/playground).
