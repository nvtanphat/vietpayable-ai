"""Convert integer VND amounts into standard Vietnamese words for synthetic VAT invoices."""

from __future__ import annotations

from decimal import Decimal

_DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_SCALES = ("", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ")


def _read_triple(value: int, full: bool) -> str:
    hundreds = value // 100
    tens = (value % 100) // 10
    ones = value % 10
    parts: list[str] = []
    if hundreds > 0 or full:
        parts.append(f"{_DIGITS[hundreds]} trăm")
    if tens > 1:
        parts.append(f"{_DIGITS[tens]} mươi")
        if ones == 1:
            parts.append("mốt")
        elif ones == 4:
            parts.append("tư")
        elif ones == 5:
            parts.append("lăm")
        elif ones > 0:
            parts.append(_DIGITS[ones])
    elif tens == 1:
        parts.append("mười")
        if ones == 5:
            parts.append("lăm")
        elif ones > 0:
            parts.append(_DIGITS[ones])
    elif ones > 0:
        if hundreds > 0 or full:
            parts.append("lẻ")
        parts.append(_DIGITS[ones])
    return " ".join(parts)


def vnd_to_words(amount: str | int | Decimal) -> str:
    """Render VND integer amount as natural capitalized Vietnamese words."""
    n = int(Decimal(str(amount)).quantize(Decimal("1")))
    if n == 0:
        return "Không đồng chẵn"
    prefix = "Âm " if n < 0 else ""
    n = abs(n)
    groups: list[int] = []
    while n > 0:
        groups.append(n % 1000)
        n //= 1000
    words: list[str] = []
    for idx in range(len(groups) - 1, -1, -1):
        val = groups[idx]
        if val == 0:
            continue
        full = idx < len(groups) - 1
        chunk = _read_triple(val, full=full)
        scale = _SCALES[idx] if idx < len(_SCALES) else ""
        words.append(f"{chunk} {scale}".strip())
    sentence = f"{prefix}{' '.join(words)} đồng chẵn".strip()
    return sentence[0].upper() + sentence[1:]
