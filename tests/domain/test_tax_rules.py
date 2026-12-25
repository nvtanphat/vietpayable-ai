"""Unit tests for effective-dated VAT rules and boundary dates."""

from datetime import date
from decimal import Decimal

from domain.tax_rules import resolve_vat_rate


def test_vat_relief_8_valid_on_2026_12_31() -> None:
    decision = resolve_vat_rate(date(2026, 12, 31), "eligible_relief_goods")
    assert decision.rate == Decimal("0.08")
    assert decision.requires_review is True  # legal status pending official review


def test_vat_relief_8_not_applied_on_2027_01_01() -> None:
    decision = resolve_vat_rate(date(2027, 1, 1), "eligible_relief_goods")
    assert decision.rate == Decimal("0.10") or decision.rule_id is None
    assert decision.requires_review is True


def test_vat_relief_excludes_telecommunications() -> None:
    decision = resolve_vat_rate(date(2026, 6, 15), "telecommunications")
    assert decision.rate == Decimal("0.10")
    assert decision.excluded_from_relief is True


def test_unknown_category_routes_to_review() -> None:
    decision = resolve_vat_rate(date(2026, 5, 1), "mystery_category")
    assert decision.requires_review is True
    assert decision.rule_id is None
