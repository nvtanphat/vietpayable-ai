"""Regression tests for Vietnamese VND decimal parsing and header-anchored table bounds."""

from __future__ import annotations

from decimal import Decimal

from document_ai.ir import TextToken
from document_ai.pdf_extractor import _PATTERNS, _safe_dec
from document_ai.table_reconstruction import _build_header_bounds, _role_for_token


def _tok(tid: str, text: str, x0: float, x1: float) -> TextToken:
    return TextToken(tid, 1, text, [[x0, 100.0], [x1, 100.0], [x1, 110.0], [x0, 110.0]], 1.0, "pdf_text")


def test_safe_dec_handles_vi_thousand_dots_and_percent() -> None:
    assert _safe_dec("150.000") == Decimal("150000")
    assert _safe_dec("14.580.000") == Decimal("14580000")
    assert _safe_dec("12.5") == Decimal("12.5")
    assert _safe_dec("12,5") == Decimal("12.5")
    assert _safe_dec("8%") == Decimal("0.08")


def test_html_invoice_header_patterns_match_vietnamese_labels() -> None:
    sample = (
        "Đơn vị bán hàng: Công ty TNHH Mẫu MST: 9999000034 "
        "Đơn vị mua hàng: Công ty CP Mua MST: 9998000002 "
        "Số PO: PO-00034 Cộng tiền hàng (chưa thuế): 50.569.428 "
        "Tổng tiền thuế GTGT: 4.052.944 Tổng cộng tiền thanh toán: 54.622.372"
    )
    assert _PATTERNS["seller_tax_id"].search(sample).group(1) == "9999000034"  # type: ignore[union-attr]
    assert _PATTERNS["buyer_tax_id"].search(sample).group(1) == "9998000002"  # type: ignore[union-attr]
    assert _PATTERNS["po_reference"].search(sample).group(1) == "PO-00034"  # type: ignore[union-attr]
    assert _safe_dec(_PATTERNS["total_amount"].search(sample).group(1)) == Decimal("54622372")  # type: ignore[union-attr]


def test_header_bounds_isolate_wrapped_description_from_sku_and_uom() -> None:
    hdr = [
        _tok("h1", "STT", 45.0, 57.6),
        _tok("h2", "Mã", 75.2, 85.2),
        _tok("h3", "hàng", 87.3, 104.1),
        _tok("h4", "Tên", 159.2, 171.0),
        _tok("h5", "hàng", 173.1, 190.0),
        _tok("h6", "hóa,", 192.1, 206.8),
        _tok("h7", "dịch", 208.9, 223.0),
        _tok("h8", "vụ", 225.1, 233.3),
        _tok("h9", "ĐVT", 284.0, 297.8),
        _tok("h10", "SL", 314.4, 322.6),
        _tok("h11", "Đơn", 342.0, 355.4),
        _tok("h12", "giá", 357.5, 367.9),
        _tok("h13", "%", 384.6, 390.6),
        _tok("h14", "CK", 392.7, 401.8),
        _tok("h15", "Tiền", 418.6, 433.1),
        _tok("h16", "CK", 435.2, 444.2),
        _tok("h17", "Thành", 464.7, 485.7),
        _tok("h18", "tiền", 487.8, 501.0),
        _tok("h19", "TS", 520.5, 528.9),
        _tok("h20", "GTGT", 531.0, 548.8),
    ]
    bounds = _build_header_bounds(hdr, 595.0)
    assert len(bounds) == 10
    assert _role_for_token(_tok("t1", "mở", 120.2, 129.7), 595.0, bounds) == "description"
    assert _role_for_token(_tok("t2", "thuật", 262.0, 278.0), 595.0, bounds) == "description"
    assert _role_for_token(_tok("t3", "hop", 286.0, 296.0), 595.0, bounds) == "uom"
