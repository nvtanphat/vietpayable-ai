"""Smoke test ensuring all 36 synthetic VAT layout families render required fields."""

from __future__ import annotations

from data_engine.html_templates import build_invoice_html
from data_engine.invoice_builder import build_invoice_corpus
from data_engine.procurement import build_procurement_ledger


def test_all_layout_families_render_required_data_fields() -> None:
    corpus = build_invoice_corpus(build_procurement_ledger())
    seen: set[str] = set()
    for rec in corpus:
        fam = rec["layout_family"]
        if fam in seen:
            continue
        html_doc = build_invoice_html(rec, "SYNTHETIC TEST DATA - NOT A LEGAL INVOICE")
        for req in ("invoice_number", "invoice_date", "seller_tax_id", "total_amount", "subtotal_amount"):
            assert f"data-field='{req}'" in html_doc or f'data-field="{req}"' in html_doc
        seen.add(fam)
        if len(seen) == 36:
            break
    assert len(seen) == 36
