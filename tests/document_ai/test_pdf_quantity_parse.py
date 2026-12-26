"""Regression tests for disambiguating 3-decimal vs Vietnamese thousand-dot quantities."""

from __future__ import annotations

from decimal import Decimal

from document_ai.pdf_extractor import _disambiguate_quantity


def test_disambiguate_three_decimal_erp_quantities() -> None:
    # TEST-02157: 2.500 * 131350 = 328375 (not 2500!)
    assert _disambiguate_quantity("2.500", Decimal("131350"), Decimal("0"), Decimal("328375")) == Decimal("2.500")
    # TEST-02277: 50.000 * 434400 = 21720000 (not 50000!)
    assert _disambiguate_quantity("50.000", Decimal("434400"), Decimal("0"), Decimal("21720000")) == Decimal("50.000")
    # Discounted row (TEST-02128: 2.5 * 828800 - 41440 = 2030560)
    assert _disambiguate_quantity("2.500", Decimal("828800"), Decimal("41440"), Decimal("2030560")) == Decimal("2.500")


def test_disambiguate_vietnamese_bulk_integer_quantity() -> None:
    # Genuine Vietnamese thousands separator: 1.500 bolts * 2000 = 3000000
    assert _disambiguate_quantity("1.500", Decimal("2000"), Decimal("0"), Decimal("3000000")) == Decimal("1500")
