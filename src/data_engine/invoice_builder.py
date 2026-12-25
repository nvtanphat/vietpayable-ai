"""Canonical synthetic VAT invoice dataset builder across 36 layout families and 6 strata."""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from domain.config import load_yaml
from domain.tax_rules import resolve_vat_rate, rounding_policy
from domain.values import round_decimal

_BUYERS = (
    ("9998000001", "Công ty Cổ phần Sản xuất Sao Việt (MẪU)", "KCN VSIP 1, Bình Dương"),
    ("9998000002", "Công ty TNHH Phân phối Đông Nam (MẪU)", "Quận 7, TP. Hồ Chí Minh"),
    ("9998000003", "Công ty TNHH Cơ điện Thăng Long (MẪU)", "KCN Bắc Thăng Long, Hà Nội"),
)


def _build_line_records(
    tx: dict[str, Any],
    inv_date: date,
    stratum: str,
    rng: random.Random,
    money_q: Decimal,
) -> tuple[list[dict[str, Any]], Decimal, Decimal, list[str]]:
    base_lines = list(tx["po_lines"])
    # Ensure multipage invoices genuinely overflow onto 2+ A4 pages with continued headers.
    target_min = 38 if stratum == "multipage_invoices" else (7 if stratum == "complex_tables" else 1)
    while len(base_lines) < target_min:
        proto = dict(rng.choice(tx["po_lines"]))
        proto["po_line_id"] = f"{proto['po_line_id']}-R{len(base_lines)+1}"
        proto["name"] = f"{proto['name']} — mô tả kỹ thuật mở rộng giao theo đợt tại kho"
        base_lines.append(proto)

    scenario = tx["scenario"]
    items: list[dict[str, Any]] = []
    subtotal = Decimal("0")
    tax_total = Decimal("0")
    expected_flags: list[str] = []

    for idx, ln in enumerate(base_lines, start=1):
        qty = Decimal(ln["ordered_qty"])
        price = Decimal(ln["unit_price"])
        uom = ln["uom"]
        sku = ln["sku"]
        if idx == 1 and scenario == "partial_invoice":
            qty = round_decimal(qty * Decimal("0.5"), Decimal("0.001"))
        elif idx == 1 and scenario == "price_mismatch":
            price = price + Decimal("5000")
            expected_flags.append("PRICE_MISMATCH")
        elif idx == 1 and scenario == "uom_mismatch":
            uom = "thung" if uom != "thung" else "cai"
            expected_flags.append("UOM_MISMATCH")
        elif idx == 1 and scenario == "unknown_sku":
            sku = f"UNK-{idx:04d}"
            expected_flags.append("UNKNOWN_SKU")

        disc_rate = Decimal(str(rng.choice(["0", "0", "0", "0.02", "0.05"])))
        gross = qty * price
        disc_amt = round_decimal(gross * disc_rate, money_q)
        line_amt = round_decimal(gross - disc_amt, money_q)
        decision = resolve_vat_rate(inv_date, ln["category"])
        vat_rate = decision.rate if decision.rate is not None else Decimal("0.10")
        vat_amt = round_decimal(line_amt * vat_rate, money_q)
        subtotal += line_amt
        tax_total += vat_amt
        items.append({
            "row_id": str(idx),
            "po_line_id": ln["po_line_id"],
            "sku": sku,
            "description": ln["name"],
            "uom": uom,
            "quantity": str(qty),
            "unit_price": str(price),
            "discount_rate": str(disc_rate),
            "discount_amount": str(disc_amt),
            "line_amount": str(line_amt),
            "vat_rate": str(vat_rate),
            "vat_amount": str(vat_amt),
        })

    if scenario == "overbilling":
        expected_flags.append("OVERBILLING_QTY")
    if scenario == "missing_po":
        expected_flags.append("MISSING_PO")
    if scenario == "waiting_receipt":
        expected_flags.append("WAITING_RECEIPT")
    if scenario == "supplier_mismatch":
        expected_flags.append("SUPPLIER_MISMATCH")
    if scenario == "duplicate_invoice":
        expected_flags.append("DUPLICATE_INVOICE")
    if scenario == "adjustment":
        expected_flags.append("ADJUSTMENT_OR_REPLACEMENT")
    if scenario == "cancellation":
        expected_flags.append("CANCELLATION_INVOICE")

    return items, subtotal, tax_total, sorted(set(expected_flags))


def _make_invoice_record(
    doc_idx: int,
    split: str,
    stratum: str,
    tx: dict[str, Any],
    family: dict[str, Any],
    rng: random.Random,
    money_q: Decimal,
    xml_version: str,
) -> dict[str, Any]:
    buyer_mst, buyer_name, buyer_addr = rng.choice(_BUYERS)
    inv_date = date.fromisoformat(tx["po_date"]) + timedelta(days=rng.randint(1, 20))
    if inv_date.year > 2026:
        inv_date = date(2026, 12, rng.randint(15, 31))
    channel = "photo" if stratum == "phone_photos" else ("scan" if stratum == "low_quality_scans" else "digital")
    lines, subtotal, tax_total, expected_flags = _build_line_records(tx, inv_date, stratum, rng, money_q)
    printed_total = subtotal + tax_total
    if tx["scenario"] == "amount_mismatch":
        printed_total = printed_total + Decimal("1000")
        expected_flags.append("AMOUNT_MISMATCH")
    doc_type = "adjustment" if tx["scenario"] == "adjustment" else ("cancellation" if tx["scenario"] == "cancellation" else "standard")
    seller_mst = "9999999999" if tx["scenario"] == "supplier_mismatch" else tx["supplier_tax_id"]
    po_ref = None if tx["scenario"] == "missing_po" else tx["po_number"]

    return {
        "document_id": f"{split.upper()}-{doc_idx:05d}",
        "split": split,
        "dev_subset": None,
        "stratum": stratum,
        "channel": channel,
        "layout_family": family["id"],
        "layout_style": family,
        "transaction_id": tx["transaction_id"],
        "supplier_id": tx["supplier_id"],
        "document_type": doc_type,
        "xml_version": xml_version,
        "invoice_form": "1",
        "invoice_series": f"C26T{chr(65 + (doc_idx % 20))}{chr(65 + ((doc_idx // 20) % 20))}",
        "invoice_number": f"{doc_idx:07d}",
        "invoice_date": inv_date.isoformat(),
        "currency": "VND",
        "po_reference": po_ref,
        "seller": {"name": tx["supplier_name"], "tax_id": seller_mst, "address": tx["supplier_address"]},
        "buyer": {"name": buyer_name, "tax_id": buyer_mst, "address": buyer_addr},
        "line_items": lines,
        "subtotal_amount": str(subtotal),
        "total_tax_amount": str(tax_total),
        "total_amount": str(printed_total),
        "computed_total_amount": str(subtotal + tax_total),
        "expected_exception_codes": expected_flags,
        "provenance": {"track": "P", "synthetic": True, "license": "internal-synthetic-fictional"},
    }


def build_invoice_corpus(ledger: dict[str, Any], seed: int | None = None) -> list[dict[str, Any]]:
    """Build 2,000 train + 100 dev + 200 frozen test canonical invoices with group separation."""
    cfg = load_yaml("configs/data_generation.yaml")
    actual_seed = int(cfg["seed"] if seed is None else seed)
    rng = random.Random(actual_seed + 101)
    money_q, _, _ = rounding_policy()
    xml_version = str(cfg["rendering"]["xml_version_label"])
    txs = list(ledger["transactions"])
    rng.shuffle(txs)

    # Disjoint supplier pools guarantee zero supplier/transaction leakage across splits.
    sup_ids = sorted({t["supplier_id"] for t in txs})
    train_sups = set(sup_ids[:75])
    dev_sups = set(sup_ids[75:85])
    test_sups = set(sup_ids[85:])
    train_txs = [t for t in txs if t["supplier_id"] in train_sups]
    dev_txs = [t for t in txs if t["supplier_id"] in dev_sups]
    test_txs = [t for t in txs if t["supplier_id"] in test_sups]

    all_fams = list(cfg["layout_families"]["families"])
    heldout_n = int(cfg["layout_families"]["heldout_test_family_count"])
    train_fams = all_fams[:-heldout_n]
    test_heldout_fams = all_fams[-heldout_n:]
    dev_fams = train_fams

    records: list[dict[str, Any]] = []
    doc_idx = 1
    strata_plan = list(cfg["train_primary_strata"].items())
    for stratum, count in strata_plan:
        for i in range(int(count)):
            tx = train_txs[(doc_idx - 1) % len(train_txs)]
            fam = train_fams[i % len(train_fams)]
            records.append(_make_invoice_record(doc_idx, "train", stratum, tx, fam, rng, money_q, xml_version))
            doc_idx += 1

    dev_n = int(cfg["splits"]["dev_originals"])
    sel_cutoff = int(dev_n * float(cfg["splits"]["dev_selection_ratio"]))
    strata_names = [s for s, _ in strata_plan]
    for i in range(dev_n):
        tx = dev_txs[i % len(dev_txs)]
        fam = dev_fams[i % len(dev_fams)]
        rec = _make_invoice_record(doc_idx, "dev", strata_names[i % len(strata_names)], tx, fam, rng, money_q, xml_version)
        rec["dev_subset"] = "selection" if i < sel_cutoff else "calibration"
        records.append(rec)
        doc_idx += 1

    test_n = int(cfg["splits"]["test_originals"])
    for i in range(test_n):
        tx = test_txs[i % len(test_txs)]
        slot = i // 2
        fam = test_heldout_fams[slot % len(test_heldout_fams)] if i % 2 == 0 else train_fams[slot % len(train_fams)]
        rec = _make_invoice_record(doc_idx, "test", strata_names[i % len(strata_names)], tx, fam, rng, money_q, xml_version)
        rec["test_cohort"] = "heldout_layout" if i % 2 == 0 else "representative"
        records.append(rec)
        doc_idx += 1

    return records
