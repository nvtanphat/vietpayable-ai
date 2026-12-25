"""Deterministic XML, PDF, PNG, and polygon annotation renderer for synthetic VAT invoices."""

from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pypdfium2 as pdfium
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    r"C:\Windows\Fonts\arial.ttf",
)
_FONT_NAME = "VietSans"
_FONT_READY = False


def ensure_unicode_font() -> str:
    """Register a Unicode font with full Vietnamese diacritic support."""
    global _FONT_READY
    if _FONT_READY:
        return _FONT_NAME
    env_font = os.environ.get("VIETPAYABLE_FONT_PATH", "")
    candidates = (env_font, *_FONT_CANDIDATES) if env_font else _FONT_CANDIDATES
    for fp in candidates:
        if fp and Path(fp).is_file():
            pdfmetrics.registerFont(TTFont(_FONT_NAME, fp))
            _FONT_READY = True
            return _FONT_NAME
    raise FileNotFoundError("No Unicode TTF font supporting Vietnamese glyphs found")


def render_invoice_xml(record: dict[str, Any], namespace: str) -> bytes:
    """Serialize canonical invoice dict into deterministic UTF-8 XML."""
    root = ET.Element("HDon", {"xmlns": namespace})
    dl = ET.SubElement(root, "DLHDon")
    tt = ET.SubElement(dl, "TTChung")
    fields = (
        ("PBan", record["xml_version"]),
        ("KHMSHDon", record["invoice_form"]),
        ("KHHDon", record["invoice_series"]),
        ("SHDon", record["invoice_number"]),
        ("NLap", record["invoice_date"]),
        ("DVTTe", record["currency"]),
    )
    for tag, val in fields:
        ET.SubElement(tt, tag).text = str(val)
    if record.get("po_reference"):
        ET.SubElement(tt, "SoPO").text = str(record["po_reference"])

    nd = ET.SubElement(dl, "NDHDon")
    seller = ET.SubElement(nd, "NBan")
    ET.SubElement(seller, "Ten").text = record["seller"]["name"]
    ET.SubElement(seller, "MST").text = record["seller"]["tax_id"]
    ET.SubElement(seller, "DChi").text = record["seller"]["address"]
    buyer = ET.SubElement(nd, "NMua")
    ET.SubElement(buyer, "Ten").text = record["buyer"]["name"]
    ET.SubElement(buyer, "MST").text = record["buyer"]["tax_id"]
    ET.SubElement(buyer, "DChi").text = record["buyer"]["address"]

    items_el = ET.SubElement(nd, "DSHHDVu")
    for ln in record["line_items"]:
        node = ET.SubElement(items_el, "HHDVu")
        for tag, key in (
            ("STT", "row_id"), ("MHHDVu", "sku"), ("THHDVu", "description"),
            ("DVTinh", "uom"), ("SLuong", "quantity"), ("DGia", "unit_price"),
            ("TLCKhau", "discount_rate"), ("STCKhau", "discount_amount"),
            ("ThTien", "line_amount"), ("TSuat", "vat_rate"), ("TThue", "vat_amount"),
        ):
            ET.SubElement(node, tag).text = str(ln[key])

    totals = ET.SubElement(nd, "TToan")
    ET.SubElement(totals, "TgTCThue").text = str(record["subtotal_amount"])
    ET.SubElement(totals, "TgTThue").text = str(record["total_tax_amount"])
    ET.SubElement(totals, "TgTTTBSo").text = str(record["total_amount"])
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _draw_text_ann(
    c: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    field: str,
    page: int,
    scale: float,
    page_h: float,
    font_size: float,
    anns: list[dict[str, Any]],
) -> None:
    c.setFont(_FONT_NAME, font_size)
    c.drawString(x, y, text)
    w = max(8.0, c.stringWidth(text, _FONT_NAME, font_size))
    top_y = (page_h - (y + font_size)) * scale
    bot_y = (page_h - (y - 2.0)) * scale
    x0, x1 = x * scale, (x + w) * scale
    anns.append({
        "field": field,
        "text": text,
        "page": page,
        "polygon": [[round(x0, 2), round(top_y, 2)], [round(x1, 2), round(top_y, 2)], [round(x1, 2), round(bot_y, 2)], [round(x0, 2), round(bot_y, 2)]],
        "visible_fraction": 1.0,
        "visibility_status": "visible",
    })


def _draw_header(
    c: canvas.Canvas,
    rec: dict[str, Any],
    style: dict[str, str],
    w: float,
    h: float,
    scale: float,
    anns: list[dict[str, Any]],
    watermark: str,
) -> float:
    hs = style["header_style"]
    accent = "#b91c1c" if hs == "classic_red_border" else ("#0f766e" if hs == "accent_stripe_left" else "#1e293b")
    c.setFillColor(colors.HexColor(accent))
    if hs == "accent_stripe_left":
        c.rect(24, h - 126, 6, 102, stroke=0, fill=1)
    title_x = 155 if hs == "centered_banner" else (w - 310 if hs == "right_logo_left_title" else 36)
    c.setFont(_FONT_NAME, 12)
    c.drawString(title_x, h - 38, "HÓA ĐƠN GIÁ TRỊ GIA TĂNG (DỮ LIỆU MẪU)")
    c.setFillColor(colors.HexColor("#94a3b8"))
    c.setFont(_FONT_NAME, 7)
    c.drawString(36, h - 22, watermark)
    c.setFillColor(colors.black)
    meta_x = 36 if hs == "sidebar_meta" else w - 175
    party_x = 195 if hs == "sidebar_meta" else 36
    _draw_text_ann(c, meta_x, h - 50, f"Số: {rec['invoice_number']}", "invoice_number", 1, scale, h, 8.5, anns)
    _draw_text_ann(c, meta_x, h - 63, f"Ký hiệu: {rec['invoice_series']}", "invoice_series", 1, scale, h, 7.5, anns)
    _draw_text_ann(c, meta_x, h - 76, f"Ngày: {rec['invoice_date']}", "invoice_date", 1, scale, h, 7.5, anns)
    if rec.get("po_reference"):
        _draw_text_ann(c, meta_x, h - 89, f"PO: {rec['po_reference']}", "po_reference", 1, scale, h, 7.5, anns)
    buyer_x = 310 if hs == "split_seller_buyer" else party_x
    buyer_y0 = h - 70 if hs == "split_seller_buyer" else h - 102
    _draw_text_ann(c, party_x, h - 70, f"Đơn vị bán: {rec['seller']['name']}", "seller_name", 1, scale, h, 7.5, anns)
    _draw_text_ann(c, party_x, h - 83, f"MST bán: {rec['seller']['tax_id']}", "seller_tax_id", 1, scale, h, 7.5, anns)
    _draw_text_ann(c, buyer_x, buyer_y0, f"Người mua: {rec['buyer']['name']}", "buyer_name", 1, scale, h, 7.5, anns)
    _draw_text_ann(c, buyer_x, buyer_y0 - 13, f"MST mua: {rec['buyer']['tax_id']}", "buyer_tax_id", 1, scale, h, 7.5, anns)
    if style["table_style"] in ("boxed_grid", "dense_boxed") or hs == "boxed_form":
        c.setStrokeColor(colors.HexColor("#cbd5e1"))
        c.rect(30, h - 126, w - 60, 80, stroke=1, fill=0)
    return h - 148


def render_invoice_pdf_and_pages(
    record: dict[str, Any],
    dpi: int,
    watermark: str,
) -> tuple[bytes, list[bytes], list[dict[str, Any]]]:
    """Render clean multi-page PDF with wrapped Vietnamese text, discount col, and exact annotations."""
    ensure_unicode_font()
    buf = BytesIO()
    w, h = A4
    scale = dpi / 72.0
    c = canvas.Canvas(buf, pagesize=A4)
    anns: list[dict[str, Any]] = []
    style = record["layout_style"]
    page_num = 1
    y = _draw_header(c, record, style, w, h, scale, anns, watermark)
    col_x = (34, 56, 112, 266, 298, 334, 386, 434, 488, 532)
    headers = ("STT", "Mã hàng", "Tên hàng hóa, dịch vụ", "ĐVT", "SL", "Đơn giá", "CK", "Thành tiền", "VAT", "")
    c.setFont(_FONT_NAME, 7.0)
    for cx, label in zip(col_x[:-1], headers[:-1], strict=True):
        c.drawString(cx, y, label)
    y -= 14

    for ri, ln in enumerate(record["line_items"]):
        wrapped = simpleSplit(str(ln["description"]), _FONT_NAME, 6.8, 148)[:2]
        row_h = 18 if len(wrapped) == 1 else 26
        if y - row_h < 105:
            c.showPage()
            page_num += 1
            y = h - 48
            c.setFont(_FONT_NAME, 7.0)
            for cx, label in zip(col_x[:-1], headers[:-1], strict=True):
                c.drawString(cx, y, label)
            y -= 14
        if style["table_style"] == "zebra_stripes" and ri % 2 == 1:
            c.setFillColor(colors.HexColor("#f1f5f9"))
            c.rect(30, y - row_h + 12, w - 60, row_h, stroke=0, fill=1)
            c.setFillColor(colors.black)
        elif style["table_style"] in ("boxed_grid", "dense_boxed", "horizontal_rules"):
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.line(30, y - row_h + 12, w - 30, y - row_h + 12)
        rid = ln["row_id"]
        _draw_text_ann(c, col_x[0], y, str(rid), f"line.{rid}.row_id", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[1], y, ln["sku"], f"line.{rid}.sku", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[2], y, wrapped[0], f"line.{rid}.description", page_num, scale, h, 6.8, anns)
        if len(wrapped) > 1:
            c.setFont(_FONT_NAME, 6.8)
            c.drawString(col_x[2], y - 9, wrapped[1])
        _draw_text_ann(c, col_x[3], y, ln["uom"], f"line.{rid}.uom", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[4], y, ln["quantity"], f"line.{rid}.quantity", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[5], y, ln["unit_price"], f"line.{rid}.unit_price", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[6], y, ln["discount_amount"], f"line.{rid}.discount_amount", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[7], y, ln["line_amount"], f"line.{rid}.line_amount", page_num, scale, h, 6.8, anns)
        _draw_text_ann(c, col_x[8], y, ln["vat_rate"], f"line.{rid}.vat_rate", page_num, scale, h, 6.8, anns)
        y -= row_h

    if y < 90:
        c.showPage()
        page_num += 1
        y = h - 60
    y -= 12
    tot_x = 40 if style["totals_style"] == "full_width_band" else 340
    _draw_text_ann(c, tot_x, y, f"Cộng tiền hàng: {record['subtotal_amount']}", "subtotal_amount", page_num, scale, h, 8, anns)
    _draw_text_ann(c, tot_x, y - 16, f"Tiền thuế GTGT: {record['total_tax_amount']}", "total_tax_amount", page_num, scale, h, 8, anns)
    _draw_text_ann(c, tot_x, y - 32, f"Tổng thanh toán: {record['total_amount']}", "total_amount", page_num, scale, h, 9, anns)
    c.save()

    pdf_bytes = buf.getvalue()
    pdf_doc = pdfium.PdfDocument(pdf_bytes)
    png_pages: list[bytes] = []
    for i in range(len(pdf_doc)):
        bitmap = pdf_doc[i].render(scale=scale)
        pil_img = bitmap.to_pil()
        pb = BytesIO()
        pil_img.save(pb, format="PNG")
        png_pages.append(pb.getvalue())
    pdf_doc.close()
    return pdf_bytes, png_pages, anns
