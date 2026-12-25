"""Unicode NFC, identifier, and locale-aware Decimal helpers."""

from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_WHITESPACE_RE = re.compile(r"\s+")
_UOM_ALIASES: dict[str, str] = {
    "cai": "cai",
    "cái": "cai",
    "chiếc": "cai",
    "chiec": "cai",
    "pcs": "cai",
    "pc": "cai",
    "unit": "cai",
    "bộ": "bo",
    "bo": "bo",
    "set": "bo",
    "hộp": "hop",
    "hop": "hop",
    "box": "hop",
    "thùng": "thung",
    "thung": "thung",
    "carton": "thung",
    "kg": "kg",
    "kilogram": "kg",
    "mét": "m",
    "met": "m",
    "m": "m",
    "lít": "lit",
    "lit": "lit",
    "l": "lit",
    "giờ": "gio",
    "gio": "gio",
    "hr": "gio",
}


def normalize_text_nfc(value: str) -> str:
    """Apply Unicode NFC normalization and collapse repeated whitespace."""
    normalized = unicodedata.normalize("NFC", value)
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def normalize_identifier(value: str) -> str:
    """Normalize an invoice/tax/PO identifier while preserving leading zeros."""
    return normalize_text_nfc(value)


def normalize_uom(value: str) -> str:
    """Map common Vietnamese/English units of measure to canonical keys."""
    key = normalize_text_nfc(value).lower()
    return _UOM_ALIASES.get(key, key)


def strip_diacritics(value: str) -> str:
    """Fold Vietnamese diacritics for lexical retrieval (never for critical EM)."""
    decomposed = unicodedata.normalize("NFD", value.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def parse_decimal_locale(raw: str | int | Decimal, locale: str = "en") -> Decimal:
    """Parse numeric text using explicit locale separators into Decimal."""
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, int) and not isinstance(raw, bool):
        return Decimal(raw)
    cleaned = normalize_text_nfc(str(raw)).replace(" ", "")
    if not cleaned:
        raise ValueError("Empty numeric string")
    if locale == "vi":
        cleaned = _normalize_vi_number(cleaned)
    elif locale == "en":
        cleaned = cleaned.replace(",", "")
    else:
        raise ValueError(f"Unsupported numeric locale: {locale}")
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value '{raw}' for locale '{locale}'") from exc
    if not value.is_finite():
        raise ValueError(f"Non-finite decimal value: '{raw}'")
    return value


def _normalize_vi_number(text: str) -> str:
    if "," in text and "." in text:
        return text.replace(".", "").replace(",", ".")
    if "," in text:
        return text.replace(",", ".")
    if text.count(".") >= 1 and all(len(p) == 3 for p in text.split(".")[1:]):
        return text.replace(".", "")
    return text


def round_decimal(value: Decimal, quantum: Decimal) -> Decimal:
    """Round Decimal deterministically using ROUND_HALF_UP."""
    return value.quantize(quantum, rounding=ROUND_HALF_UP)
