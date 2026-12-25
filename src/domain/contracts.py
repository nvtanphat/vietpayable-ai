"""Canonical extraction, evidence, and invoice contracts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class FieldStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    UNREADABLE = "unreadable"
    NOT_APPLICABLE = "not_applicable"


class FieldProvenance(StrEnum):
    OBSERVED = "observed"
    DERIVED = "derived"
    USER_CORRECTED = "user_corrected"


class DocumentRoute(StrEnum):
    XML = "xml"
    DIGITAL_PDF = "digital_pdf"
    SCAN = "scan"
    PHOTO = "photo"


class EvidenceSpan(BaseModel):
    page: int | None = None
    polygon: list[list[float]] | None = None
    xml_path: str | None = None
    token_ids: list[str] = Field(default_factory=list)
    snippet: str | None = None


class ExtractedField(BaseModel):
    raw: str | None = None
    normalized: Any | None = None
    status: FieldStatus = FieldStatus.MISSING
    provenance: FieldProvenance = FieldProvenance.OBSERVED
    evidence: EvidenceSpan = Field(default_factory=EvidenceSpan)
    confidence: float | None = None


class LineItemRecord(BaseModel):
    row_id: str
    page: int = 1
    sku: ExtractedField = Field(default_factory=ExtractedField)
    description: ExtractedField = Field(default_factory=ExtractedField)
    uom: ExtractedField = Field(default_factory=ExtractedField)
    quantity: ExtractedField = Field(default_factory=ExtractedField)
    unit_price: ExtractedField = Field(default_factory=ExtractedField)
    discount_rate: ExtractedField = Field(default_factory=ExtractedField)
    discount_amount: ExtractedField = Field(default_factory=ExtractedField)
    line_amount: ExtractedField = Field(default_factory=ExtractedField)
    vat_rate: ExtractedField = Field(default_factory=ExtractedField)
    vat_amount: ExtractedField = Field(default_factory=ExtractedField)


class TaxBreakdownRow(BaseModel):
    vat_rate: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal


class InvoiceDocument(BaseModel):
    schema_version: str = "1.0.0"
    document_id: str
    route: DocumentRoute
    xml_version: str | None = None
    authenticity_verified: bool = False
    model_version: str | None = None
    invoice_series: ExtractedField = Field(default_factory=ExtractedField)
    invoice_form: ExtractedField = Field(default_factory=ExtractedField)
    invoice_number: ExtractedField = Field(default_factory=ExtractedField)
    invoice_date: ExtractedField = Field(default_factory=ExtractedField)
    currency: ExtractedField = Field(default_factory=ExtractedField)
    po_reference: ExtractedField = Field(default_factory=ExtractedField)
    seller_name: ExtractedField = Field(default_factory=ExtractedField)
    seller_tax_id: ExtractedField = Field(default_factory=ExtractedField)
    buyer_name: ExtractedField = Field(default_factory=ExtractedField)
    buyer_tax_id: ExtractedField = Field(default_factory=ExtractedField)
    subtotal_amount: ExtractedField = Field(default_factory=ExtractedField)
    total_tax_amount: ExtractedField = Field(default_factory=ExtractedField)
    total_amount: ExtractedField = Field(default_factory=ExtractedField)
    line_items: list[LineItemRecord] = Field(default_factory=list)
    tax_breakdown: list[TaxBreakdownRow] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)


def decimal_field(raw: str | None, normalized: Decimal | None, xml_path: str | None = None) -> ExtractedField:
    """Create a Decimal-backed ExtractedField with observed provenance."""
    if raw is None or raw == "":
        return ExtractedField(status=FieldStatus.MISSING, provenance=FieldProvenance.OBSERVED)
    return ExtractedField(
        raw=raw,
        normalized=normalized,
        status=FieldStatus.PRESENT if normalized is not None else FieldStatus.UNREADABLE,
        provenance=FieldProvenance.OBSERVED,
        evidence=EvidenceSpan(xml_path=xml_path),
        confidence=1.0 if xml_path else None,
    )


def text_field(raw: str | None, normalized: str | None, xml_path: str | None = None) -> ExtractedField:
    """Create a text-backed ExtractedField with observed provenance."""
    if raw is None or raw == "":
        return ExtractedField(status=FieldStatus.MISSING, provenance=FieldProvenance.OBSERVED)
    return ExtractedField(
        raw=raw,
        normalized=normalized,
        status=FieldStatus.PRESENT,
        provenance=FieldProvenance.OBSERVED,
        evidence=EvidenceSpan(xml_path=xml_path),
        confidence=1.0 if xml_path else None,
    )


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None
