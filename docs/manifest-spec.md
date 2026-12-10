# `tools.yaml` Manifest Specification (v1)

`tools.yaml` is the single source of truth for an MCP server managed by Kurator (`kurator-mcp`). Manual edits are preserved across `kurator sync` and validated strictly before serving.

## Top-Level Structure

```yaml
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: sha256:...
  base_url: https://api.example.com
auth:
  type: bearer          # none | bearer | api_key
  env: API_TOKEN        # uppercase env var name only (never literal secrets)
  in: header            # header | query (for api_key)
  name: X-API-Key       # header or query parameter name (for api_key)
  prefix: Bearer        # header prefix (for bearer)
tools:
  - name: get_order_details
    description: "Fetch order summary along with shipment tracking details."
    inputs:
      order_id:
        type: string
        required: true
        description: "Order identifier"
    steps:
      - call: getOrder
        map:
          id: $.order_id
        save_as: order
      - call: getShipment
        map:
          order_id: $order.id
        save_as: shipment
    output:
      pick: ["id", "status", "total", "trackingCode"]
      max_bytes: 32768  # validated within 256..1,048,576 bytes
    readonly: true
excluded:
  - deleteOrder
  - adminResetCache
```

## Mapping Expressions

- `$.input_name`: Reads `input_name` (or nested `$.input_obj.field`) from validated MCP tool arguments.
- `$alias.field`: Reads `field` from the JSON response captured by an earlier step with `save_as: alias`.
- Any literal string/integer/boolean not starting with `$` is forwarded as a constant value.

## Validation Rules (`kurator validate` / `kurator serve`)

`kurator serve` enforces `--strict` validation by default (pass `--no-strict` to downgrade missing-operation coverage or hash drift to warnings):

1. `source.base_url` must be a valid `http://` or `https://` URL with a non-empty hostname.
2. Every `step.call` must match an existing `operationId` in the OpenAPI spec.
3. Every `{path_param}` placeholder in the matched OpenAPI operation path must appear in `step.map`.
4. Every `$.input` must be declared in `tool.inputs`, and every `$alias.field` must reference an earlier `save_as`.
5. `readonly: true` cannot be set if any step calls `POST`, `PUT`, `PATCH`, or `DELETE`.
6. If set, `output.max_bytes` must be within `[256, 1048576]`.
7. Under `--strict`, every OpenAPI operation must appear either in `tools[].steps` or in `excluded`, and `source.spec_hash` must match the loaded spec.
8. Literal secret fields and credential patterns (`kurator.security.redaction.contains_secret_pattern`) fail validation immediately.
9. An operation that is called by a tool step **and** listed in `excluded` is an **error in every mode** (strict or not). The runtime additionally refuses such a tool before any HTTP request (fail-closed), even if the manifest was loaded without the validator.
10. Under `--strict`, an empty `source.spec_hash` is an error (drift cannot be detected); non-strict mode only warns.

## Missing Values in `map`

`map` entries are resolved before the HTTP request is built:

- `$.input` that was not provided by the caller (optional input), or `$alias.field` that is absent in the earlier response, resolves to *nothing* and the parameter is **omitted** from the request (no `null` is sent).
- A missing value for a **path parameter** is an error raised **before any HTTP request** (`Missing required path parameter ...`).
- A missing value for a **required query parameter, header or top-level JSON body property** (as marked in the OpenAPI spec) is also an error raised **before any HTTP request**. This applies to every step of a chain: if `$alias.field` is absent in an earlier response, the later request is not sent. Values supplied by upstream `auth` (an `api_key` in query or header, the bearer `Authorization` header) count as present. The error names the parameter and says whether its `map` entry resolved to no value or it is not mapped at all.
- `kurator validate` warns (in strict and non-strict mode) when a step does not map a required query parameter, header or body property at all. Declare the matching tool input as `required: true` so MCP argument validation rejects the call even earlier.
- Optional parameters with a missing value are still omitted.
- Required cookie parameters are not checked (cookies are not part of the supported subset).
- Literal (non-`$`) values are always forwarded.

## `output.pick`

`output.pick` projects the listed fields (dotted paths allowed) from objects, lists and common collection envelopes (`items`, `data`, `results`, `orders`, `records`) to keep agent context small.

- **Fallback:** if none of the listed fields exist in an object, the **whole original object is returned unchanged**.
- `pick` is a context-size tool, **not a confidentiality control**. It does not guarantee that sensitive fields are removed; never rely on it to hide secrets or personal data.
- Output is additionally truncated to `output.max_bytes` and framed in `_kurator_untrusted_data`.

## Supported OpenAPI Subset

Kurator ingests OpenAPI 3.0 / 3.1 documents (YAML or JSON) with these limits:

- Only **local** `$ref`s (`#/...`) are resolved. External file/URL references are not supported and are rejected.
- Request bodies are supported for **`application/json`** only. `multipart/form-data`, `application/x-www-form-urlencoded` and binary bodies are not supported.
- Remote spec URLs must be public `http(s)` hosts (SSRF guard), uncompressed (`Accept-Encoding: identity`; encoded responses are refused) and within the size limit.
- Operations without `operationId` receive a generated id (reported in the quality warnings); prefer explicit ids.
