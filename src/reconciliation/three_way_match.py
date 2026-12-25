"""Deterministic three-way matching (Invoice - PO - GR) using Decimal arithmetic."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from domain.config import load_yaml
from domain.values import normalize_identifier, normalize_uom


@dataclass(frozen=True)
class PurchaseOrderLine:
    po_number: str
    line_id: str
    supplier_tax_id: str
    sku: str
    uom: str
    ordered_qty: Decimal
    unit_price: Decimal
    already_billed_qty: Decimal = Decimal("0")


@dataclass(frozen=True)
class GoodsReceiptLine:
    gr_number: str
    po_number: str
    po_line_id: str
    sku: str
    uom: str
    received_qty: Decimal


@dataclass(frozen=True)
class InvoiceMatchLine:
    line_id: str
    sku: str | None
    description: str
    uom: str
    quantity: Decimal
    unit_price: Decimal
    line_amount: Decimal


@dataclass(frozen=True)
class InvoiceMatchInput:
    invoice_key: str
    content_sha256: str
    supplier_tax_id: str
    po_numbers: list[str]
    lines: list[InvoiceMatchLine]
    printed_total: Decimal
    computed_total: Decimal
    document_type: str = "standard"


@dataclass(frozen=True)
class LineAllocationResult:
    invoice_line_id: str
    po_line_id: str | None
    matched_sku: str | None
    eligible_qty: Decimal
    billed_qty: Decimal
    qty_variance: Decimal
    price_variance: Decimal
    reason_codes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class MatchResult:
    auto_ready: bool
    reason_codes: list[str]
    lines: list[LineAllocationResult]


def _eligible_received_qty(po_line: PurchaseOrderLine, gr_lines: list[GoodsReceiptLine]) -> Decimal:
    total_rec = sum(
        (g.received_qty for g in gr_lines if g.po_number == po_line.po_number and g.po_line_id == po_line.line_id),
        Decimal("0"),
    )
    return max(Decimal("0"), total_rec - po_line.already_billed_qty)


def _match_single_line(
    line: InvoiceMatchLine,
    po_pool: list[PurchaseOrderLine],
    gr_lines: list[GoodsReceiptLine],
    policy: dict[str, object],
    reserved: dict[str, Decimal],
) -> LineAllocationResult:
    sku = normalize_identifier(line.sku).upper() if line.sku else ""
    matches = [p for p in po_pool if p.sku.upper() == sku]
    if not matches:
        return LineAllocationResult(
            line.line_id, None, None, Decimal("0"), line.quantity, line.quantity, Decimal("0"), ["UNKNOWN_SKU"]
        )
    po = matches[0]
    if normalize_uom(line.uom) != normalize_uom(po.uom):
        return LineAllocationResult(
            line.line_id, po.line_id, po.sku, Decimal("0"), line.quantity, line.quantity, Decimal("0"), ["UOM_MISMATCH"]
        )
    eligible = max(Decimal("0"), _eligible_received_qty(po, gr_lines) - reserved.get(po.line_id, Decimal("0")))
    qty_tol = Decimal(str(policy["quantity_tolerance_abs"]))
    price_tol = Decimal(str(policy["unit_price_tolerance_abs"]))
    qty_var = line.quantity - eligible
    price_var = line.unit_price - po.unit_price
    codes: list[str] = []
    if eligible == 0 and po.ordered_qty > po.already_billed_qty:
        codes.append("WAITING_RECEIPT")
    elif qty_var > qty_tol:
        codes.append("OVERBILLING_QTY")
    elif line.quantity < po.ordered_qty and qty_var <= qty_tol:
        codes.append("PARTIAL_RECEIPT_OK")
    if abs(price_var) > price_tol:
        codes.append("PRICE_MISMATCH")
    if not codes:
        codes.append("MATCHED")
    alloc_qty = min(line.quantity, eligible)
    reserved[po.line_id] = reserved.get(po.line_id, Decimal("0")) + alloc_qty
    return LineAllocationResult(
        line.line_id, po.line_id, po.sku, eligible, line.quantity, qty_var, price_var, codes
    )


def match_invoice(
    inv: InvoiceMatchInput,
    po_lines: list[PurchaseOrderLine],
    gr_lines: list[GoodsReceiptLine],
    seen_keys: set[str],
    seen_hashes: set[str],
) -> MatchResult:
    """Execute deterministic three-way reconciliation with zero LLM decisions."""
    policy = load_yaml("configs/matching_policy.yaml")["matching"]
    codes: set[str] = set()
    if inv.document_type in ("adjustment", "replacement"):
        codes.add("ADJUSTMENT_OR_REPLACEMENT")
    if inv.document_type == "cancellation":
        codes.add("CANCELLATION_INVOICE")
    if inv.invoice_key in seen_keys or inv.content_sha256 in seen_hashes:
        codes.add("DUPLICATE_INVOICE")
    if not inv.po_numbers:
        codes.add("MISSING_PO")
    po_pool = [p for p in po_lines if p.po_number in set(inv.po_numbers)]
    if inv.po_numbers and any(p.supplier_tax_id != inv.supplier_tax_id for p in po_pool):
        codes.add("SUPPLIER_MISMATCH")
    total_tol = Decimal(str(policy["invoice_total_tolerance_abs"]))
    if abs(inv.printed_total - inv.computed_total) > total_tol:
        codes.add("AMOUNT_MISMATCH")

    reserved: dict[str, Decimal] = {}
    line_results = [_match_single_line(ln, po_pool, gr_lines, policy, reserved) for ln in inv.lines]
    for lr in line_results:
        codes.update(lr.reason_codes)

    blocking = codes - {"MATCHED", "PARTIAL_RECEIPT_OK"}
    return MatchResult(auto_ready=len(blocking) == 0 and len(line_results) > 0, reason_codes=sorted(codes), lines=line_results)
