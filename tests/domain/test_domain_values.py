"""Unit tests for domain normalization and Decimal parsing."""

from decimal import Decimal

import pytest

from domain.values import (
    normalize_identifier,
    normalize_text_nfc,
    parse_decimal_locale,
    round_decimal,
)


def test_normalize_text_nfc_combines_nfd_vietnamese() -> None:
    nfd = "Ho\u0301a \u0111o\u031bn gia\u0301 tri\u0323 gia ta\u0306ng"
    result = normalize_text_nfc(nfd)
    assert result == "Hóa đơn giá trị gia tăng"


def test_normalize_identifier_preserves_leading_zeros() -> None:
    assert normalize_identifier("  00012345  ") == "00012345"
    assert normalize_identifier("0102030405-001") == "0102030405-001"


def test_parse_decimal_locale_vietnamese_and_standard() -> None:
    assert parse_decimal_locale("1.234.567,89", locale="vi") == Decimal("1234567.89")
    assert parse_decimal_locale("150.000", locale="vi") == Decimal("150000")
    assert parse_decimal_locale("1,234.50", locale="en") == Decimal("1234.50")
    assert parse_decimal_locale("12345.678", locale="en") == Decimal("12345.678")


def test_parse_decimal_locale_rejects_invalid_value() -> None:
    with pytest.raises(ValueError):
        parse_decimal_locale("not-a-number", locale="vi")


def test_round_decimal_half_up() -> None:
    assert round_decimal(Decimal("10.5"), Decimal("1")) == Decimal("11")
    assert round_decimal(Decimal("12.345"), Decimal("0.01")) == Decimal("12.35")
