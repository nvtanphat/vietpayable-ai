"""Pydantic request and response schemas for VietPayable API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class FieldCorrectionRequest(BaseModel):
    expected_version: int
    reason: str = Field(min_length=3, max_length=500)
    updates: dict[str, str | None]


class ApproveRequest(BaseModel):
    expected_version: int
    reason: str = Field(default="Reviewed and approved", max_length=500)


class InvoiceSummary(BaseModel):
    id: int
    document_id: str
    filename: str
    route: str
    status: str
    version: int
    invoice_number: str | None = None
    seller_tax_id: str | None = None
    total_amount: str | None = None
    auto_ready: bool
    reason_codes: list[str]
    erp_draft_id: str | None = None
    created_at: str


class HealthResponse(BaseModel):
    status: str
    database: str
    erpnext_configured: bool
    extra: dict[str, Any] = Field(default_factory=dict)
