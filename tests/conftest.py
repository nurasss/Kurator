"""Shared pytest fixtures for Kurator test suite (zero network, zero external LLM)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from kurator.curate.llm import LLMResponse
from kurator.ingest import OpenAPISpecModel, parse_openapi

SAMPLE_SPEC_YAML = """
openapi: "3.1.0"
info:
  title: Orders Demo API
  version: "1.0.0"
  description: Orders & shipments API for unit tests.
servers:
  - url: https://api.orders.test/v1
components:
  securitySchemes:
    bearerAuth:
      type: http
      scheme: bearer
  schemas:
    Order:
      type: object
      properties:
        id: { type: string, example: "ord-42" }
        status: { type: string, enum: [new, paid, shipped], example: "paid" }
        total: { type: number, example: 12500 }
        internal_debug_blob: { type: string, example: "trace" }
    Shipment:
      type: object
      properties:
        shipment_id: { type: string, example: "shp-99" }
        order_id: { type: string, example: "ord-42" }
        carrier: { type: string, example: "KazPost" }
paths:
  /orders:
    get:
      operationId: listOrders
      tags: [orders]
      summary: List orders by customer or status
      parameters:
        - name: customer_id
          in: query
          required: false
          schema: { type: string }
        - name: status
          in: query
          required: false
          schema: { type: string, enum: [new, paid, shipped] }
        - name: page_token
          in: query
          required: false
          schema: { type: string }
      responses:
        "200":
          description: Orders
          content:
            application/json:
              schema:
                type: object
                properties:
                  items:
                    type: array
                    items: { $ref: "#/components/schemas/Order" }
    post:
      operationId: createOrder
      tags: [orders]
      summary: Create a new order
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [customer_id, total]
              properties:
                customer_id: { type: string }
                total: { type: number }
      responses:
        "201":
          description: Created
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Order" }
  /orders/{order_id}:
    get:
      operationId: getOrder
      tags: [orders]
      summary: Get single order
      parameters:
        - name: order_id
          in: path
          required: true
          schema: { type: string }
      responses:
        "200":
          description: Order
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Order" }
    patch:
      operationId: updateOrderStatus
      tags: [orders]
      summary: Update order status
      parameters:
        - name: order_id
          in: path
          required: true
          schema: { type: string }
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [status]
              properties:
                status: { type: string, enum: [new, paid, shipped] }
      responses:
        "200":
          description: Updated
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Order" }
    put:
      operationId: replaceOrder
      tags: [orders]
      summary: Replace full order payload
      parameters:
        - name: order_id
          in: path
          required: true
          schema: { type: string }
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                status: { type: string }
      responses:
        "200":
          description: Replaced
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Order" }
    delete:
      operationId: deleteOrder
      tags: [admin]
      summary: Permanently delete order
      parameters:
        - name: order_id
          in: path
          required: true
          schema: { type: string }
      responses:
        "204":
          description: Deleted
  /orders/{order_id}/shipment:
    get:
      operationId: getOrderShipment
      tags: [orders]
      summary: Get shipment tracking for an order
      parameters:
        - name: order_id
          in: path
          required: true
          schema: { type: string }
      responses:
        "200":
          description: Shipment
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Shipment" }
  /healthz:
    get:
      tags: [system]
      responses:
        "200":
          description: Health check
          content:
            application/json:
              schema:
                type: object
                properties:
                  ok: { type: boolean }
"""


class FakeLLMClient:
    """Deterministic fake LLM client for unit tests."""

    def __init__(
        self, responses: list[str] | None = None, *, error: Exception | None = None
    ) -> None:
        self._responses = list(responses or [])
        self._error = error
        self.calls: list[list[dict[str, Any]]] = []

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResponse:
        self.calls.append(messages)
        if self._error is not None:
            raise self._error
        content = self._responses.pop(0) if self._responses else "{}"
        return LLMResponse(
            content=content,
            prompt_tokens=150,
            completion_tokens=80,
            cost_usd=0.0001,
            model="fake/test-model",
        )


@pytest.fixture()
def sample_spec_file(tmp_path: Path) -> Path:
    path = tmp_path / "openapi.yaml"
    path.write_text(SAMPLE_SPEC_YAML, encoding="utf-8")
    return path


@pytest.fixture()
def sample_spec(sample_spec_file: Path) -> OpenAPISpecModel:
    return parse_openapi(sample_spec_file)
