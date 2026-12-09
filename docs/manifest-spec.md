# `tools.yaml` Manifest Specification (v1)

`tools.yaml` is the single source of truth for an MCP server managed by Kurator. Manual edits are preserved across `kurator sync` and validated against the OpenAPI spec before serving.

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
      max_bytes: 32768
    readonly: true
excluded:
  - deleteOrder
  - adminResetCache
```

## Mapping Expressions

- `$.input_name`: Reads `input_name` (or nested `$.input_obj.field`) from validated MCP tool arguments.
- `$alias.field`: Reads `field` from the JSON response captured by an earlier step with `save_as: alias`.
- Any literal string/integer/boolean not starting with `$` is forwarded as a constant value.

## Validation Rules (`kurator validate`)

1. Every `step.call` must match an existing `operationId` in the OpenAPI spec.
2. Every `$.input` must be declared in `tool.inputs`, and every `$alias.field` must reference an earlier `save_as`.
3. `readonly: true` cannot be set if any step calls `POST`, `PUT`, `PATCH`, or `DELETE`.
4. With `--strict`, every OpenAPI operation must appear either in `tools[].steps` or in `excluded`, and `source.spec_hash` must match the loaded spec.
5. Any literal secret field or secret pattern fails validation immediately.
