"""Reusable SVG and palette helpers for synthetic Vietnamese VAT HTML invoices."""

from __future__ import annotations

import hashlib
import html
from collections import defaultdict
from decimal import Decimal
from typing import Any

PALETTES = (
    ("#1e3a8a", "#eff6ff", "#bfdbfe"),  # VNPT-like navy
    ("#b91c1c", "#fef2f2", "#fecaca"),  # Classic red VAT form
    ("#0f766e", "#f0fdfa", "#99f6e4"),  # Industrial teal
    ("#1d4ed8", "#f8fafc", "#cbd5e1"),  # MISA-like cobalt
    ("#334155", "#f8fafc", "#cbd5e1"),  # Viettel-like slate
    ("#7c2d12", "#fff7ed", "#fed7aa"),  # Warm amber manufacturing
)


def fmt_vi_money(val: str | Decimal) -> str:
    """Format a numeric value with Vietnamese thousand dots and decimal comma."""
    d = Decimal(str(val))
    if d == d.to_integral_value():
        return f"{int(d):,}".replace(",", ".")
    s = f"{d:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return s.rstrip("0").rstrip(",")


def svg_logo(seed_text: str, accent: str) -> str:
    """Generate a deterministic fictional company monogram SVG."""
    h = hashlib.sha256(seed_text.encode("utf-8")).digest()
    initials = "".join(w[0] for w in seed_text.split()[:2] if w.isalnum()).upper() or "VP"
    r1 = 10 + (h[0] % 8)
    return (
        f'<svg width="46" height="46" viewBox="0 0 46 46" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="44" height="44" rx="{6 + (h[1] % 10)}" fill="{accent}"/>'
        f'<circle cx="{15 + (h[2] % 14)}" cy="14" r="{r1 // 2}" fill="rgba(255,255,255,0.22)"/>'
        f'<text x="23" y="29" text-anchor="middle" fill="#fff" font-size="16" font-weight="700" '
        f'font-family="DejaVu Sans,Arial,sans-serif">{html.escape(initials)}</text></svg>'
    )


def svg_qr(payload: str, accent: str) -> str:
    """Generate a deterministic decorative QR-like lookup matrix (not a real tax QR)."""
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    cells = []
    size = 11
    for r in range(size):
        for c in range(size):
            corner = (r < 3 and c < 3) or (r < 3 and c >= size - 3) or (r >= size - 3 and c < 3)
            bit = (digest[(r * size + c) % len(digest)] >> ((r + c) % 8)) & 1
            if corner or bit:
                cells.append(f'<rect x="{c * 4 + 2}" y="{r * 4 + 2}" width="3.6" height="3.6" fill="{accent if corner else "#111827"}"/>')
    return f'<svg width="48" height="48" viewBox="0 0 48 48" style="border:1px solid #cbd5e1;background:#fff">{"".join(cells)}</svg>'


def vat_summary_rows(lines: list[dict[str, Any]]) -> str:
    """Aggregate net and VAT amounts per tax rate into HTML table rows."""
    buckets: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for ln in lines:
        rate_str = f"{int(Decimal(ln['vat_rate']) * 100)}%"
        buckets[rate_str][0] += Decimal(ln["line_amount"])
        buckets[rate_str][1] += Decimal(ln["vat_amount"])
    return "".join(
        f"<tr><td>Thuế suất {rate}</td><td class='num'>{fmt_vi_money(net)}</td>"
        f"<td class='num'>{fmt_vi_money(tax)}</td><td class='num'>{fmt_vi_money(net + tax)}</td></tr>"
        for rate, (net, tax) in sorted(buckets.items())
    )
