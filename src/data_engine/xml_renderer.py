"""Deterministic UTF-8 XML serializer for synthetic Vietnamese VAT invoices."""

from __future__ import annotations

from typing import Any
from xml.etree import ElementTree as ET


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
