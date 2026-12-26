"""Pydantic request and response schemas for VietPayable API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class LineItemEditIn(BaseModel):
    row_id: str = Field(min_length=1, max_length=16)
    sku: str = Field(default="", max_length=64)
    description: str = Field(default="", max_length=500)
    uom: str = Field(default="", max_length=32)
    quantity: str = Field(default="0", max_length=32)
    unit_price: str = Field(default="0", max_length=32)
    line_amount: str = Field(default="0", max_length=32)
    vat_rate: str = Field(default="0", max_length=16)


class FieldCorrectionRequest(BaseModel):
    expected_version: int
    reason: str = Field(min_length=3, max_length=500)
    updates: dict[str, str | None]
    line_items: list[LineItemEditIn] | None = None


class RematchRequest(BaseModel):
    expected_version: int
    po_reference: str | None = Field(default=None, max_length=64)


class BatchExportRequest(BaseModel):
    invoice_ids: list[int] = Field(min_length=1, max_length=200)


class ApproveRequest(BaseModel):
    expected_version: int
    reason: str = Field(default="Reviewed and approved", max_length=500)


class RejectRequest(BaseModel):
    expected_version: int
    reason: str = Field(min_length=3, max_length=500)


class PurchaseOrderLineIn(BaseModel):
    po_number: str = Field(min_length=1, max_length=64)
    po_line_id: str = Field(min_length=1, max_length=64)
    supplier_tax_id: str = Field(min_length=1, max_length=32)
    supplier_name: str = Field(default="", max_length=256)
    sku: str = Field(min_length=1, max_length=64)
    uom: str = Field(min_length=1, max_length=32)
    ordered_qty: str = Field(min_length=1, max_length=32)
    unit_price: str = Field(min_length=1, max_length=32)
    already_billed_qty: str = Field(default="0", max_length=32)


class GoodsReceiptLineIn(BaseModel):
    gr_number: str = Field(min_length=1, max_length=64)
    po_number: str = Field(min_length=1, max_length=64)
    po_line_id: str = Field(min_length=1, max_length=64)
    sku: str = Field(min_length=1, max_length=64)
    uom: str = Field(min_length=1, max_length=32)
    received_qty: str = Field(min_length=1, max_length=32)


class InvoiceSummary(BaseModel):
    id: int
    document_id: str
    filename: str
    route: str
    status: str
    version: int
    invoice_number: str | None = None
    seller_tax_id: str | None = None
    seller_name: str | None = None
    po_reference: str | None = None
    total_amount: str | None = None
    auto_ready: bool
    match_status: str = "pending_po"
    reliability_score: float | None = None
    reliability_kind: str | None = None
    reason_codes: list[str]
    erp_draft_id: str | None = None
    created_at: str


class HealthResponse(BaseModel):
    status: str
    database: str
    erpnext_configured: bool
    extra: dict[str, Any] = Field(default_factory=dict)
