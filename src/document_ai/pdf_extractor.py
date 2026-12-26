"""Deterministic extraction from trusted digital PDF Document IR."""

from __future__ import annotations

import re
from decimal import Decimal

from document_ai.grounding import align_value_to_tokens
from document_ai.ir import DocumentIR, extract_digital_pdf_ir
from document_ai.table_reconstruction import reconstruct_table_rows
from domain.contracts import (
    DocumentRoute,
    EvidenceSpan,
    ExtractedField,
    FieldProvenance,
    FieldStatus,
    InvoiceDocument,
    LineItemRecord,
)
from domain.values import (
    normalize_identifier,
    normalize_text_nfc,
    normalize_uom,
    parse_decimal_locale,
    round_decimal,
)

_PATTERNS: dict[str, re.Pattern[str]] = {
    "invoice_form": re.compile(r"Mẫu\s+số:\s*([A-Za-z0-9-]+)"),
    "invoice_number": re.compile(r"Số:\s*([A-Za-z0-9-]+)"),
    "invoice_series": re.compile(r"Ký hiệu:\s*([A-Za-z0-9-]+)"),
    "invoice_date": re.compile(r"Ngày:\s*(\d{4}-\d{2}-\d{2})"),
    "currency": re.compile(r"Đơn\s+vị\s+tiền\s+tệ:\s*([A-Z]{3})"),
    "po_reference": re.compile(r"(?:Số\s+)?PO:\s*([A-Za-z0-9-]+)"),
    "seller_name": re.compile(r"Đơn vị bán(?:\s+hàng)?:\s*(.+?)\s*MST(?:\s+bán)?:"),
    "seller_tax_id": re.compile(r"Đơn vị bán(?:\s+hàng)?:.+?MST(?:\s+bán)?:\s*([0-9-]+)"),
    "buyer_name": re.compile(r"(?:Đơn vị|Người)\s+mua(?:\s+hàng)?:\s*(.+?)\s*MST(?:\s+mua)?:"),
    "buyer_tax_id": re.compile(r"(?:Đơn vị|Người)\s+mua(?:\s+hàng)?:.+?MST(?:\s+mua)?:\s*([0-9-]+)"),
    "subtotal_amount": re.compile(r"Cộng tiền hàng(?:\s*\(chưa thuế\))?:\s*([0-9.,]+)"),
    "total_tax_amount": re.compile(r"(?:Tổng\s+)?[Tt]iền thuế GTGT:\s*([0-9.,]+)"),
    "total_amount": re.compile(r"Tổng(?:\s+cộng)?(?:\s+tiền)?\s+thanh toán:\s*([0-9.,]+)"),
}
_VI_INT_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")


def _disambiguate_quantity(
    raw: str | None,
    unit_price: Decimal | None,
    discount_amount: Decimal | None,
    line_amount: Decimal | None,
) -> Decimal | None:
    """Resolve ambiguous 3-decimal vs thousand-dot quantities (e.g. '2.500') via row arithmetic."""
    if not raw:
        return None
    cleaned = raw.strip().rstrip("%").strip()
    if not cleaned:
        return None
    if "," not in cleaned and _VI_INT_RE.match(cleaned) and unit_price and line_amount:
        try:
            q_en = parse_decimal_locale(cleaned, locale="en")
            q_vi = parse_decimal_locale(cleaned, locale="vi")
        except ValueError:
            return _safe_dec(raw)
        disc = discount_amount or Decimal("0")
        err_en = abs((q_en * unit_price - disc) - line_amount)
        err_vi = abs((q_vi * unit_price - disc) - line_amount)
        return q_en if err_en <= err_vi else q_vi
    return _safe_dec(raw)


def _safe_dec(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    is_pct = raw.strip().endswith("%")
    cleaned = raw.strip().rstrip("%").strip()
    if not cleaned:
        return None
    # Vietnamese VND thousand-dot grouping (e.g. "150.000", "14.580.000") must use vi locale first.
    order = ("vi", "en") if ("," in cleaned or _VI_INT_RE.match(cleaned)) else ("en", "vi")
    for loc in order:
        try:
            val = parse_decimal_locale(cleaned, locale=loc)
            return val / Decimal("100") if is_pct else val
        except ValueError:
            continue
    return None


def _field_from_match(raw: str | None, field_type: str, tokens: list, is_money: bool = False) -> ExtractedField:
    if not raw:
        return ExtractedField(status=FieldStatus.MISSING, provenance=FieldProvenance.OBSERVED)
    gm = align_value_to_tokens(raw, tokens, field_type=field_type)
    norm = _safe_dec(raw) if is_money else normalize_identifier(raw)
    return ExtractedField(
        raw=raw,
        normalized=norm,
        status=FieldStatus.PRESENT if norm is not None else FieldStatus.UNREADABLE,
        provenance=FieldProvenance.OBSERVED,
        evidence=EvidenceSpan(page=gm.page, polygon=gm.polygon, token_ids=gm.token_ids),
        confidence=0.98 if gm.supported and not gm.ambiguous else 0.5,
    )


def extract_from_digital_pdf(pdf_bytes: bytes, document_id: str) -> tuple[InvoiceDocument, DocumentIR]:
    """Extract canonical invoice from trusted digital PDF text layer + token grounding."""
    ir = extract_digital_pdf_ir(pdf_bytes, document_id)
    tokens = [t for p in ir.pages for t in p.tokens]
    full_text = normalize_text_nfc(" ".join(t.text for t in tokens))
    found: dict[str, str | None] = {}
    for key, pat in _PATTERNS.items():
        m = pat.search(full_text)
        found[key] = normalize_text_nfc(m.group(1)) if m else None

    rows = reconstruct_table_rows(ir)
    line_items: list[LineItemRecord] = []
    for row in rows:
        sku_raw = row.cells.get("sku")
        desc_raw = row.cells.get("description")
        uom_raw = row.cells.get("uom")
        qty_raw = row.cells.get("quantity")
        price_raw = row.cells.get("unit_price")
        disc_raw = row.cells.get("discount_amount")
        amt_raw = row.cells.get("line_amount")
        vat_raw = row.cells.get("vat_rate")
        price_field = _field_from_match(price_raw, "money", row.tokens, is_money=True)
        disc_field = _field_from_match(disc_raw, "money", row.tokens, is_money=True)
        amt_field = _field_from_match(amt_raw, "money", row.tokens, is_money=True)
        qty_field = _field_from_match(qty_raw, "money", row.tokens, is_money=True)
        qty_norm = _disambiguate_quantity(
            qty_raw,
            price_field.normalized if isinstance(price_field.normalized, Decimal) else None,
            disc_field.normalized if isinstance(disc_field.normalized, Decimal) else None,
            amt_field.normalized if isinstance(amt_field.normalized, Decimal) else None,
        )
        qty_field = ExtractedField(
            raw=qty_field.raw,
            normalized=qty_norm,
            status=FieldStatus.PRESENT if qty_norm is not None else qty_field.status,
            provenance=qty_field.provenance,
            evidence=qty_field.evidence,
            confidence=qty_field.confidence,
        )
        disc_rate_raw = row.cells.get("discount_rate")
        disc_rate_field = _field_from_match(disc_rate_raw, "money", row.tokens, is_money=True)
        vat_rate_field = _field_from_match(vat_raw, "money", row.tokens, is_money=True)
        # vat_amount is rarely printed per row; mark DERIVED explicitly (never OBSERVED).
        vat_amt_norm = (
            round_decimal(amt_field.normalized * vat_rate_field.normalized, Decimal("1"))
            if isinstance(amt_field.normalized, Decimal) and isinstance(vat_rate_field.normalized, Decimal)
            else None
        )
        vat_amt_field = ExtractedField(
            raw=str(vat_amt_norm) if vat_amt_norm is not None else None,
            normalized=vat_amt_norm,
            status=FieldStatus.PRESENT if vat_amt_norm is not None else FieldStatus.MISSING,
            provenance=FieldProvenance.DERIVED,
        )
        line_items.append(LineItemRecord(
            row_id=row.row_id,
            page=row.page,
            sku=_field_from_match(sku_raw, "sku", row.tokens),
            description=ExtractedField(raw=desc_raw, normalized=desc_raw, status=FieldStatus.PRESENT if desc_raw else FieldStatus.MISSING, confidence=0.95),
            uom=ExtractedField(raw=uom_raw, normalized=normalize_uom(uom_raw) if uom_raw else None, status=FieldStatus.PRESENT if uom_raw else FieldStatus.MISSING, confidence=0.95),
            quantity=qty_field,
            unit_price=price_field,
            discount_rate=disc_rate_field,
            discount_amount=disc_field,
            line_amount=amt_field,
            vat_rate=vat_rate_field,
            vat_amount=vat_amt_field,
        ))

    flags = [] if ir.pdf_text_trusted else ["PDF_TEXT_UNTRUSTED_ROUTE_TO_VISION"]
    doc = InvoiceDocument(
        document_id=document_id,
        route=DocumentRoute.DIGITAL_PDF if ir.pdf_text_trusted else DocumentRoute.SCAN,
        invoice_form=_field_from_match(found["invoice_form"], "text", tokens),
        invoice_number=_field_from_match(found["invoice_number"], "invoice_number", tokens),
        invoice_series=_field_from_match(found["invoice_series"], "text", tokens),
        invoice_date=_field_from_match(found["invoice_date"], "text", tokens),
        currency=_field_from_match(found["currency"], "text", tokens),
        po_reference=_field_from_match(found["po_reference"], "po_reference", tokens),
        seller_name=_field_from_match(found["seller_name"], "text", tokens),
        seller_tax_id=_field_from_match(found["seller_tax_id"], "tax_id", tokens),
        buyer_name=_field_from_match(found["buyer_name"], "text", tokens),
        buyer_tax_id=_field_from_match(found["buyer_tax_id"], "tax_id", tokens),
        subtotal_amount=_field_from_match(found["subtotal_amount"], "money", tokens, is_money=True),
        total_tax_amount=_field_from_match(found["total_tax_amount"], "money", tokens, is_money=True),
        total_amount=_field_from_match(found["total_amount"], "money", tokens, is_money=True),
        line_items=line_items,
        validation_flags=flags,
    )
    return doc, ir
