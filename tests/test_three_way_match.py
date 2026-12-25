"""Unit tests for deterministic three-way matching and critical scenarios."""

from decimal import Decimal

from reconciliation.entity_resolution import CatalogItem, resolve_sku
from reconciliation.three_way_match import (
    GoodsReceiptLine,
    InvoiceMatchInput,
    InvoiceMatchLine,
    PurchaseOrderLine,
    match_invoice,
)


def _base_po_and_gr() -> tuple[list[PurchaseOrderLine], list[GoodsReceiptLine]]:
    po = [
        PurchaseOrderLine(
            po_number="PO-001",
            line_id="PO-001-1",
            supplier_tax_id="0102030405",
            sku="BRG-6205",
            uom="cai",
            ordered_qty=Decimal("100"),
            unit_price=Decimal("150000"),
            already_billed_qty=Decimal("0"),
        )
    ]
    gr = [
        GoodsReceiptLine(
            gr_number="GR-001",
            po_number="PO-001",
            po_line_id="PO-001-1",
            sku="BRG-6205",
            uom="cai",
            received_qty=Decimal("90"),
        )
    ]
    return po, gr


def test_spec_example_overbilling_and_price_variance() -> None:
    """Architecture §5 example: PO 100@150k, GR 90, Invoice 100@155k."""
    po, gr = _base_po_and_gr()
    inv = InvoiceMatchInput(
        invoice_key="0102030405|C26TAA|0000001",
        content_sha256="abc123",
        supplier_tax_id="0102030405",
        po_numbers=["PO-001"],
        lines=[
            InvoiceMatchLine(
                line_id="1",
                sku="BRG-6205",
                description="Vòng bi 6205",
                uom="cai",
                quantity=Decimal("100"),
                unit_price=Decimal("155000"),
                line_amount=Decimal("15500000"),
            )
        ],
        printed_total=Decimal("15500000"),
        computed_total=Decimal("15500000"),
    )
    res = match_invoice(inv, po, gr, seen_keys=set(), seen_hashes=set())
    assert res.auto_ready is False
    assert "OVERBILLING_QTY" in res.reason_codes
    assert "PRICE_MISMATCH" in res.reason_codes
    assert res.lines[0].qty_variance == Decimal("10")
    assert res.lines[0].price_variance == Decimal("5000")


def test_partial_receipt_matching_exact_received_qty_succeeds() -> None:
    po, gr = _base_po_and_gr()
    inv = InvoiceMatchInput(
        invoice_key="0102030405|C26TAA|0000002",
        content_sha256="def456",
        supplier_tax_id="0102030405",
        po_numbers=["PO-001"],
        lines=[
            InvoiceMatchLine(
                line_id="1",
                sku="BRG-6205",
                description="Vòng bi 6205",
                uom="cai",
                quantity=Decimal("90"),
                unit_price=Decimal("150000"),
                line_amount=Decimal("13500000"),
            )
        ],
        printed_total=Decimal("13500000"),
        computed_total=Decimal("13500000"),
    )
    res = match_invoice(inv, po, gr, seen_keys=set(), seen_hashes=set())
    assert "PARTIAL_RECEIPT_OK" in res.reason_codes
    assert "OVERBILLING_QTY" not in res.reason_codes
    assert "PRICE_MISMATCH" not in res.reason_codes


def test_duplicate_invoice_is_flagged() -> None:
    po, gr = _base_po_and_gr()
    inv = InvoiceMatchInput(
        invoice_key="0102030405|C26TAA|0000003",
        content_sha256="dup_hash",
        supplier_tax_id="0102030405",
        po_numbers=["PO-001"],
        lines=[],
        printed_total=Decimal("0"),
        computed_total=Decimal("0"),
    )
    res = match_invoice(inv, po, gr, seen_keys=set(), seen_hashes={"dup_hash"})
    assert "DUPLICATE_INVOICE" in res.reason_codes
    assert res.auto_ready is False


def test_entity_resolution_rejects_incompatible_model_attribute() -> None:
    catalog = [
        CatalogItem(sku="BRG-6205", name="Vòng bi 6205 2RS", uom="cai", model_code="6205", pack_size="1"),
        CatalogItem(sku="BRG-6206", name="Vòng bi 6206 2RS", uom="cai", model_code="6206", pack_size="1"),
    ]
    res = resolve_sku("Vòng bi 6206 2RS", raw_sku=None, raw_uom="cai", catalog=catalog)
    assert res.matched_sku == "BRG-6206" or res.abstained is True
    # Wrong model number must never auto-match BRG-6205
    res_wrong = resolve_sku("Vòng bi 6305 2RS", raw_sku=None, raw_uom="cai", catalog=catalog)
    assert res_wrong.auto_matched is False
    assert res_wrong.abstained is True
