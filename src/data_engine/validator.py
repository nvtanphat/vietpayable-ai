"""Independent dataset validator (does NOT import generator math helpers)."""

from __future__ import annotations

import hashlib
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from defusedxml import ElementTree as SafeET
from pypdf import PdfReader

from domain.values import normalize_text_nfc


def _dec(val: str) -> Decimal:
    return Decimal(str(val))


def check_record_arithmetic(rec: dict[str, Any]) -> list[str]:
    """Independently verify line, tax, and total arithmetic."""
    errors: list[str] = []
    sub = Decimal("0")
    tax = Decimal("0")
    for ln in rec["line_items"]:
        qty = _dec(ln["quantity"])
        price = _dec(ln["unit_price"])
        disc_amt = _dec(ln["discount_amount"])
        expected_line = (qty * price - disc_amt).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        printed_line = _dec(ln["line_amount"])
        if abs(expected_line - printed_line) > Decimal("1"):
            errors.append(f"line_math:{rec['document_id']}:{ln['row_id']}")
        sub += printed_line
        tax += (printed_line * _dec(ln["vat_rate"])).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if abs(sub - _dec(rec["subtotal_amount"])) > Decimal("1"):
        errors.append(f"subtotal_math:{rec['document_id']}")
    if abs(tax - _dec(rec["total_tax_amount"])) > Decimal("1"):
        errors.append(f"tax_math:{rec['document_id']}")
    expected_total = sub + tax
    is_amount_fault = "AMOUNT_MISMATCH" in rec.get("expected_exception_codes", [])
    total_diff = abs(expected_total - _dec(rec["total_amount"]))
    if not is_amount_fault and total_diff > Decimal("1"):
        errors.append(f"total_math:{rec['document_id']}")
    if is_amount_fault and total_diff <= Decimal("1"):
        errors.append(f"missing_injected_amount_mismatch:{rec['document_id']}")
    return errors


def check_xml_and_pdf(rec: dict[str, Any], xml_path: Path, pdf_path: Path) -> list[str]:
    """Verify XXE-safe XML agreement and non-empty Vietnamese PDF text layer via pypdf."""
    errors: list[str] = []
    try:
        root = SafeET.fromstring(xml_path.read_bytes(), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except Exception as exc:
        return [f"xml_parse_error:{rec['document_id']}:{exc}"]
    xml_text = " ".join(t.strip() for t in root.itertext() if t and t.strip())
    if rec["invoice_number"] not in xml_text:
        errors.append(f"xml_missing_invoice_number:{rec['document_id']}")
    if rec["total_amount"] not in xml_text:
        errors.append(f"xml_missing_total:{rec['document_id']}")

    reader = PdfReader(str(pdf_path))
    pdf_text = normalize_text_nfc(" ".join((p.extract_text() or "") for p in reader.pages))
    if rec["invoice_number"] not in pdf_text:
        errors.append(f"pdf_missing_invoice_number:{rec['document_id']}")
    if "\ufffd" in pdf_text:
        errors.append(f"pdf_replacement_glyph:{rec['document_id']}")
    return errors


def check_annotations(rec: dict[str, Any], anns: list[dict[str, Any]], page_dims: dict[int, tuple[int, int]]) -> list[str]:
    """Ensure every polygon is well-formed and visibility status is consistent."""
    errors: list[str] = []
    fields = {a["field"] for a in anns}
    for req in ("invoice_number", "invoice_date", "seller_tax_id", "total_amount"):
        if req not in fields:
            errors.append(f"missing_ann:{rec['document_id']}:{req}")
    for ann in anns:
        poly = ann.get("polygon", [])
        if len(poly) != 4:
            errors.append(f"bad_poly_len:{rec['document_id']}:{ann.get('field')}")
            continue
        if ann.get("visible_fraction", 0.0) < 0.0 or ann.get("visible_fraction", 0.0) > 1.0:
            errors.append(f"bad_visibility:{rec['document_id']}:{ann.get('field')}")
        pw, ph = page_dims.get(int(ann["page"]), (0, 0))
        if pw == 0 or ph == 0:
            errors.append(f"bad_page_ref:{rec['document_id']}:{ann.get('page')}")
    return errors


def check_split_leakage(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify zero supplier/transaction overlap across train, dev, and frozen test."""
    sup_by_split: dict[str, set[str]] = {"train": set(), "dev": set(), "test": set()}
    tx_by_split: dict[str, set[str]] = {"train": set(), "dev": set(), "test": set()}
    fams_by_split: dict[str, set[str]] = {"train": set(), "dev": set(), "test": set()}
    for r in records:
        sp = r["split"]
        sup_by_split[sp].add(r["supplier_id"])
        tx_by_split[sp].add(r["transaction_id"])
        fams_by_split[sp].add(r["layout_family"])

    sup_leaks = {
        "train_dev": len(sup_by_split["train"] & sup_by_split["dev"]),
        "train_test": len(sup_by_split["train"] & sup_by_split["test"]),
        "dev_test": len(sup_by_split["dev"] & sup_by_split["test"]),
    }
    tx_leaks = {
        "train_dev": len(tx_by_split["train"] & tx_by_split["dev"]),
        "train_test": len(tx_by_split["train"] & tx_by_split["test"]),
        "dev_test": len(tx_by_split["dev"] & tx_by_split["test"]),
    }
    all_fams = set().union(*fams_by_split.values())
    heldout = {r["layout_family"] for r in records if r.get("test_cohort") == "heldout_layout"}
    return {
        "supplier_leaks": sup_leaks,
        "transaction_leaks": tx_leaks,
        "heldout_test_layout_overlap_train": len(heldout & fams_by_split["train"]),
        "unique_layout_families": len(all_fams),
        "leak_free": sum(sup_leaks.values()) == 0 and sum(tx_leaks.values()) == 0 and len(heldout & fams_by_split["train"]) == 0,
    }


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
