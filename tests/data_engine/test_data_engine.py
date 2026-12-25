"""Golden and mutation tests for the independent dataset validator."""

from pathlib import Path

from data_engine.invoice_builder import build_invoice_corpus
from data_engine.procurement import build_procurement_ledger
from data_engine.validator import (
    check_annotations,
    check_record_arithmetic,
    check_split_leakage,
)


def _sample_record() -> dict:
    return {
        "document_id": "GOLD-00001",
        "split": "train",
        "supplier_id": "SUP-0001",
        "transaction_id": "TX-00001",
        "layout_family": "LF01",
        "expected_exception_codes": [],
        "line_items": [
            {
                "row_id": "1",
                "quantity": "10",
                "unit_price": "150000",
                "discount_amount": "0",
                "line_amount": "1500000",
                "vat_rate": "0.08",
            }
        ],
        "subtotal_amount": "1500000",
        "total_tax_amount": "120000",
        "total_amount": "1620000",
    }


def test_golden_record_passes_arithmetic() -> None:
    assert check_record_arithmetic(_sample_record()) == []


def test_mutation_wrong_total_detected() -> None:
    mutated = _sample_record()
    mutated["total_amount"] = "9999999"
    assert any("total_math" in e for e in check_record_arithmetic(mutated))


def test_mutation_bad_polygon_detected() -> None:
    anns = [
        {"field": "invoice_number", "page": 1, "polygon": [[0, 0], [1, 1]], "visible_fraction": 1.0},
        {"field": "invoice_date", "page": 1, "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "visible_fraction": 1.0},
        {"field": "seller_tax_id", "page": 1, "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "visible_fraction": 1.0},
        {"field": "total_amount", "page": 1, "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "visible_fraction": 1.5},
    ]
    errs = check_annotations(_sample_record(), anns, {1: (100, 100)})
    assert any("bad_poly_len" in e for e in errs)
    assert any("bad_visibility" in e for e in errs)


def test_mutation_split_leakage_detected() -> None:
    r1 = _sample_record()
    r2 = {**_sample_record(), "document_id": "GOLD-00002", "split": "test", "test_cohort": "heldout_layout"}
    leak = check_split_leakage([r1, r2])
    assert leak["leak_free"] is False
    assert leak["supplier_leaks"]["train_test"] == 1
    assert leak["transaction_leaks"]["train_test"] == 1
    assert leak["heldout_test_layout_overlap_train"] == 1


def test_corpus_budget_and_zero_leakage() -> None:
    ledger = build_procurement_ledger()
    assert len(ledger["suppliers"]) == 100
    assert len(ledger["skus"]) == 2000
    assert len(ledger["transactions"]) == 1000
    corpus = build_invoice_corpus(ledger)
    assert sum(1 for r in corpus if r["split"] == "train") == 2000
    assert sum(1 for r in corpus if r["split"] == "dev") == 100
    assert sum(1 for r in corpus if r["split"] == "test") == 200
    leak = check_split_leakage(corpus)
    assert leak["leak_free"] is True
    assert leak["unique_layout_families"] == 36
    assert Path("configs/data_generation.yaml").is_file()
