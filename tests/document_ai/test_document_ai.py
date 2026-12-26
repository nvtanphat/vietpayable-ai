"""Unit tests for Document AI IR, grounding, metrics, and calibration."""

from document_ai.calibration import ReliabilitySignals, compute_brier_and_ece, evaluate_abstention
from document_ai.grounding import align_value_to_tokens
from document_ai.ir import TextToken, assess_pdf_text_trust
from document_ai.metrics import binomial_upper_bound, compute_cer, evaluate_predictions


def test_pdf_text_trust_rejects_replacement_heavy_text() -> None:
    bad = "Hóa đơn \ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd 001"
    trusted, diag = assess_pdf_text_trust(bad)
    assert trusted is False
    assert diag["replacement_ratio"] > 0.01


def test_align_value_to_tokens_rejects_unsupported_hallucination() -> None:
    tokens = [
        TextToken("t1", 1, "0000042", [[0, 0], [10, 0], [10, 5], [0, 5]]),
        TextToken("t2", 1, "1.620.000", [[0, 10], [20, 10], [20, 15], [0, 15]]),
    ]
    ok = align_value_to_tokens("1620000", tokens, field_type="money")
    assert ok.supported is True and ok.ambiguous is False
    bad = align_value_to_tokens("9999999", tokens, field_type="money")
    assert bad.supported is False


def test_metrics_and_binomial_upper_bound() -> None:
    assert compute_cer("abc", "abc") == 0.0
    bound = binomial_upper_bound(0, 598, confidence=0.95)
    assert 0.0045 <= bound <= 0.0052
    res = evaluate_predictions([
        {
            "gold": {
                "invoice_number": "0000001",
                "invoice_date": "2026-06-01",
                "seller_tax_id": "9999000001",
                "subtotal_amount": "100",
                "total_tax_amount": "8",
                "total_amount": "108",
                "line_items": [{"sku": "A", "quantity": "1", "line_amount": "100"}],
            },
            "pred": {
                "invoice_number": "0000001",
                "invoice_date": "2026-06-01",
                "seller_tax_id": "9999000001",
                "subtotal_amount": "100",
                "total_tax_amount": "8",
                "total_amount": "108",
                "line_items": [{"sku": "A", "quantity": "1", "line_amount": "100"}],
            },
        }
    ])
    assert res["critical_em_macro"] == 1.0
    assert res["line_item_f1"] == 1.0


def test_calibration_vetoes_unsupported_value() -> None:
    cal = compute_brier_and_ece([0.9, 0.2], [1, 0], bins=5)
    assert 0.0 <= cal["brier"] <= 0.1
    dec = evaluate_abstention(
        ReliabilitySignals(
            ocr_confidence=0.99,
            evidence_match_ratio=1.0,
            schema_completeness=1.0,
            arithmetic_valid=True,
            schema_valid=True,
            line_items_valid=True,
            all_critical_present=True,
            duplicate_detected=False,
            po_match_ok=True,
            supported_xml_or_trusted_pdf=True,
            has_blocking_exception=False,
            unsupported_critical_count=1,
        )
    )
    assert dec.auto_ready is False
    assert "UNSUPPORTED_CRITICAL_VALUE" in dec.veto_reasons
