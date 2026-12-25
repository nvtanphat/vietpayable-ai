"""Realistic Vietnamese B2B VAT invoice HTML/CSS/SVG templates (fictional data only)."""

from __future__ import annotations

import hashlib
import html
from collections import defaultdict
from decimal import Decimal
from typing import Any

from data_engine.vi_money_words import vnd_to_words

_PALETTES = (
    ("#1e3a8a", "#eff6ff", "#bfdbfe"),  # VNPT-like navy
    ("#b91c1c", "#fef2f2", "#fecaca"),  # Classic red VAT form
    ("#0f766e", "#f0fdfa", "#99f6e4"),  # Industrial teal
    ("#1d4ed8", "#f8fafc", "#cbd5e1"),  # MISA-like cobalt
    ("#334155", "#f8fafc", "#cbd5e1"),  # Viettel-like slate
    ("#7c2d12", "#fff7ed", "#fed7aa"),  # Warm amber manufacturing
)


def _fmt_vi_money(val: str | Decimal) -> str:
    d = Decimal(str(val))
    if d == d.to_integral_value():
        return f"{int(d):,}".replace(",", ".")
    s = f"{d:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return s.rstrip("0").rstrip(",")


def _svg_logo(seed_text: str, accent: str) -> str:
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


def _svg_qr(payload: str, accent: str) -> str:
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


def _vat_summary_rows(lines: list[dict[str, Any]]) -> str:
    buckets: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for ln in lines:
        rate_str = f"{int(Decimal(ln['vat_rate']) * 100)}%"
        buckets[rate_str][0] += Decimal(ln["line_amount"])
        buckets[rate_str][1] += Decimal(ln["vat_amount"])
    rows = []
    for rate in sorted(buckets.keys()):
        net, tax = buckets[rate]
        rows.append(
            f"<tr><td>Thuế suất {rate}</td><td class='num'>{_fmt_vi_money(net)}</td>"
            f"<td class='num'>{_fmt_vi_money(tax)}</td><td class='num'>{_fmt_vi_money(net + tax)}</td></tr>"
        )
    return "".join(rows)


def _render_items(lines: list[dict[str, Any]], table_style: str) -> str:
    out = []
    for idx, ln in enumerate(lines, start=1):
        rid = html.escape(str(ln["row_id"]))
        cls = "zebra" if table_style == "zebra_stripes" and idx % 2 == 0 else ""
        disc_pct = Decimal(str(ln.get("discount_rate", "0"))) * 100
        disc_str = f"{disc_pct:.0f}%" if disc_pct > 0 else "0%"
        out.append(
            f"<tr class='{cls}'>"
            f"<td class='ctr' data-field='line.{rid}.row_id'>{rid}</td>"
            f"<td data-field='line.{rid}.sku'>{html.escape(ln['sku'])}</td>"
            f"<td class='desc' data-field='line.{rid}.description'>{html.escape(ln['description'])}</td>"
            f"<td class='ctr' data-field='line.{rid}.uom'>{html.escape(ln['uom'])}</td>"
            f"<td class='num' data-field='line.{rid}.quantity'>{html.escape(ln['quantity'])}</td>"
            f"<td class='num' data-field='line.{rid}.unit_price'>{_fmt_vi_money(ln['unit_price'])}</td>"
            f"<td class='ctr'>{disc_str}</td>"
            f"<td class='num' data-field='line.{rid}.discount_amount'>{_fmt_vi_money(ln['discount_amount'])}</td>"
            f"<td class='num' data-field='line.{rid}.line_amount'>{_fmt_vi_money(ln['line_amount'])}</td>"
            f"<td class='ctr' data-field='line.{rid}.vat_rate'>{int(Decimal(ln['vat_rate']) * 100)}%</td>"
            f"</tr>"
        )
    return "".join(out)


def _header_block(rec: dict[str, Any], accent: str, soft: str, border: str, hs: str) -> str:
    seller = rec["seller"]
    inv_no = html.escape(rec["invoice_number"])
    series = html.escape(rec["invoice_series"])
    form = html.escape(rec["invoice_form"])
    yy, mm, dd = rec["invoice_date"].split("-")
    po = html.escape(rec.get("po_reference") or "—")
    cqt_code = "M1-26-" + hashlib.sha1(rec["document_id"].encode("utf-8")).hexdigest()[:8].upper()
    logo = _svg_logo(seller["name"], accent)
    qr = _svg_qr(f"{seller['tax_id']}|{series}|{inv_no}|{rec['total_amount']}", accent)
    meta_html = (
        f"<div class='meta'>"
        f"<div>Mẫu số: <strong>{form}</strong></div>"
        f"<div>Ký hiệu: <strong data-field='invoice_series'>{series}</strong></div>"
        f"<div>Số: <strong class='inv-no' data-field='invoice_number'>{inv_no}</strong></div>"
        f"<div>Ngày: <span data-field='invoice_date'>{rec['invoice_date']}</span> ({dd}/{mm}/{yy})</div>"
        f"<div>Số PO: <strong data-field='po_reference'>{po}</strong></div>"
        f"<div class='muted'>MCCQT (mẫu): {cqt_code}</div></div>"
    )
    title_html = (
        f"<div class='title-col'><div class='inv-title' style='color:{accent}'>HÓA ĐƠN GIÁ TRỊ GIA TĂNG</div>"
        f"<div class='sub'>(Bản thể hiện của hóa đơn điện tử — DỮ LIỆU MẪU)</div>"
        f"<div class='muted'>Ngày {dd} tháng {mm} năm {yy}</div></div>"
    )
    if hs in ("sidebar_meta", "top_qr_block"):
        return f"<div class='hdr hdr-alt' style='border-color:{border};background:{soft}'>{qr}{title_html}{meta_html}</div>"
    if hs in ("centered_banner", "right_logo_left_title"):
        return f"<div class='hdr hdr-center' style='border-color:{border};background:{soft}'>{title_html}<div class='hdr-row'>{logo}{meta_html}{qr}</div></div>"
    return f"<div class='hdr' style='border-color:{border}'>{logo}{title_html}{meta_html}{qr}</div>"


def build_invoice_html(rec: dict[str, Any], watermark: str) -> str:
    """Build complete styled HTML5 Vietnamese VAT invoice with data-field markers."""
    fam_num = int(rec["layout_family"][2:])
    accent, soft, border = _PALETTES[fam_num % len(_PALETTES)]
    style = rec["layout_style"]
    hs, ts = style["header_style"], style["table_style"]
    seller, buyer = rec["seller"], rec["buyer"]
    tbl_border = "1px solid #94a3b8" if ts in ("boxed_grid", "dense_boxed") else "none"
    row_border = "none" if ts == "borderless_aligned" else "1px solid #cbd5e1"
    pad = "3px 4px" if ts == "dense_boxed" else "5px 6px"
    words = html.escape(vnd_to_words(rec["total_amount"]))
    hdr_html = _header_block(rec, accent, soft, border, hs)
    split_party = hs == "split_seller_buyer"
    party_cls = "party-grid two-col" if split_party else "party-grid"
    items_html = _render_items(rec["line_items"], ts)
    vat_rows = _vat_summary_rows(rec["line_items"])

    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 10mm 10mm 12mm 10mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: "DejaVu Sans","Liberation Sans","Noto Sans",Arial,sans-serif; font-size: 9px; color: #0f172a; margin: 0; }}
.sheet {{ position: relative; border: 1.5px solid {accent}; padding: 10px 12px; background: #fff; }}
.wm {{ font-size: 7.5px; color: #94a3b8; letter-spacing: 0.08em; text-align: center; margin-bottom: 4px; font-weight: 600; }}
.hdr {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 10px; border-bottom: 2px solid {border}; }}
.hdr-center {{ flex-direction: column; text-align: center; }}
.hdr-row {{ display: flex; width: 100%; justify-content: space-between; align-items: center; text-align: left; margin-top: 4px; }}
.title-col {{ flex: 1; text-align: center; }}
.inv-title {{ font-size: 16px; font-weight: 700; letter-spacing: 0.02em; }}
.sub {{ font-size: 8.5px; font-style: italic; color: #334155; }}
.meta {{ font-size: 8.2px; line-height: 1.45; min-width: 155px; }}
.inv-no {{ color: #b91c1c; font-size: 11px; }}
.muted {{ font-size: 7.5px; color: #64748b; }}
.party-grid {{ display: flex; flex-direction: column; gap: 6px; padding: 7px 10px; border-bottom: 1px solid {border}; }}
.party-grid.two-col {{ flex-direction: row; }}
.party-box {{ flex: 1; background: {soft}; border: 1px solid {border}; padding: 5px 8px; border-radius: 3px; line-height: 1.45; }}
table.items {{ width: 100%; border-collapse: collapse; margin-top: 6px; border: {tbl_border}; }}
table.items thead th {{ background: {accent}; color: #fff; font-weight: 600; font-size: 8px; padding: 5px 4px; border: 1px solid {accent}; }}
table.items tbody td {{ padding: {pad}; border-bottom: {row_border}; border-left: {tbl_border}; border-right: {tbl_border}; font-size: 8px; vertical-align: top; }}
table.items tr.zebra td {{ background: #f8fafc; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
.ctr {{ text-align: center; white-space: nowrap; }}
.desc {{ word-break: break-word; max-width: 165px; }}
.summary-wrap {{ display: flex; gap: 10px; margin-top: 8px; break-inside: avoid; }}
table.vat-sum {{ width: 52%; border-collapse: collapse; font-size: 8px; }}
table.vat-sum th, table.vat-sum td {{ border: 1px solid #cbd5e1; padding: 4px 5px; }}
table.vat-sum th {{ background: {soft}; color: {accent}; }}
.totals-box {{ flex: 1; border: 1px solid {border}; background: {soft}; padding: 6px 8px; font-size: 9px; line-height: 1.65; }}
.tot-row {{ display: flex; justify-content: space-between; }}
.tot-grand {{ border-top: 1.5px solid {accent}; margin-top: 3px; padding-top: 3px; font-size: 10.5px; font-weight: 700; color: {accent}; }}
.words {{ margin-top: 6px; padding: 5px 8px; border: 1px dashed {border}; font-size: 8.5px; }}
.sigs {{ display: flex; justify-content: space-between; gap: 16px; margin-top: 12px; break-inside: avoid; }}
.sig-col {{ flex: 1; text-align: center; font-size: 8.5px; min-height: 78px; }}
.sig-badge {{ display: inline-block; margin-top: 10px; padding: 5px 10px; border: 1.5px solid #16a34a; background: #f0fdf4; color: #15803d; font-size: 7.5px; text-align: left; border-radius: 3px; }}
.ftr {{ margin-top: 8px; font-size: 7px; color: #64748b; text-align: center; border-top: 1px solid #e2e8f0; padding-top: 4px; }}
</style></head><body><div class="sheet">
<div class="wm">{html.escape(watermark)}</div>
{hdr_html}
<div class="{party_cls}">
  <div class="party-box"><div><strong>Đơn vị bán hàng:</strong> <span data-field="seller_name">{html.escape(seller['name'])}</span></div>
  <div><strong>MST:</strong> <span data-field="seller_tax_id">{html.escape(seller['tax_id'])}</span> &nbsp;|&nbsp; <strong>Địa chỉ:</strong> {html.escape(seller['address'])}</div>
  <div><strong>HTTT:</strong> TM/CK &nbsp;|&nbsp; <strong>Đơn vị tiền tệ:</strong> {html.escape(rec['currency'])}</div></div>
  <div class="party-box"><div><strong>Đơn vị mua hàng:</strong> <span data-field="buyer_name">{html.escape(buyer['name'])}</span></div>
  <div><strong>MST:</strong> <span data-field="buyer_tax_id">{html.escape(buyer['tax_id'])}</span> &nbsp;|&nbsp; <strong>Địa chỉ:</strong> {html.escape(buyer['address'])}</div></div>
</div>
<table class="items"><thead><tr>
  <th>STT</th><th>Mã hàng</th><th>Tên hàng hóa, dịch vụ</th><th>ĐVT</th><th>SL</th><th>Đơn giá</th><th>% CK</th><th>Tiền CK</th><th>Thành tiền</th><th>TS GTGT</th>
</tr></thead><tbody>{items_html}</tbody></table>
<div class="summary-wrap">
  <table class="vat-sum"><thead><tr><th>Loại thuế suất</th><th class="num">Tiền chưa thuế</th><th class="num">Tiền thuế</th><th class="num">Tổng tiền</th></tr></thead><tbody>{vat_rows}</tbody></table>
  <div class="totals-box">
    <div class="tot-row"><span>Cộng tiền hàng (chưa thuế):</span><strong data-field="subtotal_amount">{_fmt_vi_money(rec['subtotal_amount'])}</strong></div>
    <div class="tot-row"><span>Tổng tiền thuế GTGT:</span><strong data-field="total_tax_amount">{_fmt_vi_money(rec['total_tax_amount'])}</strong></div>
    <div class="tot-row tot-grand"><span>Tổng cộng tiền thanh toán:</span><span data-field="total_amount">{_fmt_vi_money(rec['total_amount'])}</span></div>
  </div>
</div>
<div class="words"><strong>Số tiền viết bằng chữ:</strong> <em>{words}.</em></div>
<div class="sigs">
  <div class="sig-col"><strong>Người mua hàng</strong><div class="muted">(Ký, ghi rõ họ, tên)</div></div>
  <div class="sig-col"><strong>Người bán hàng</strong><div class="muted">(Ký điện tử, ghi rõ họ, tên)</div>
    <div class="sig-badge"><strong>&#10003; Signature Valid (MẪU TEST)</strong><br>Ký bởi: {html.escape(seller['name'])}<br>Ngày ký: {html.escape(rec['invoice_date'])}</div>
  </div>
</div>
<div class="ftr">Tài liệu tổng hợp phục vụ kiểm thử VietPayable AI — Không phải hóa đơn pháp lý. Tra cứu: fictional://einvoice/{html.escape(rec['document_id'])}</div>
</div></body></html>"""
