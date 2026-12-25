"""XXE-safe XML e-invoice parser preserving XPath evidence and leading zeros."""

from __future__ import annotations

from decimal import Decimal
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from domain.contracts import (
    DocumentRoute,
    InvoiceDocument,
    LineItemRecord,
    decimal_field,
    text_field,
)
from domain.tax_rules import supported_xml_versions
from domain.values import normalize_identifier, normalize_text_nfc, normalize_uom, parse_decimal_locale


class XmlSecurityError(ValueError):
    """Raised when XML input violates security rules (e.g. XXE/DTD/entity expansion)."""


class UnsupportedXmlVersionError(ValueError):
    """Raised when XML schema version is not listed in configs/tax_rules.yaml."""


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _find_child(parent: Element | None, name: str) -> Element | None:
    if parent is None:
        return None
    for child in parent:
        if _local_tag(child.tag) == name:
            return child
    return None


def _child_text(parent: Element | None, name: str) -> str | None:
    node = _find_child(parent, name)
    if node is None or node.text is None:
        return None
    return normalize_text_nfc(node.text)


def _dec(raw: str | None) -> Decimal | None:
    if raw is None or raw == "":
        return None
    return parse_decimal_locale(raw, locale="en")


def _parse_line(idx: int, node: Element) -> LineItemRecord:
    base = f"/HDon/DLHDon/NDHDon/DSHHDVu/HHDVu[{idx}]"
    sku_raw = _child_text(node, "MHHDVu")
    desc_raw = _child_text(node, "THHDVu")
    uom_raw = _child_text(node, "DVTinh")
    qty_raw = _child_text(node, "SLuong")
    price_raw = _child_text(node, "DGia")
    disc_rate_raw = _child_text(node, "TLCKhau")
    disc_amt_raw = _child_text(node, "STCKhau")
    amt_raw = _child_text(node, "ThTien")
    vat_rate_raw = _child_text(node, "TSuat")
    vat_amt_raw = _child_text(node, "TThue")
    return LineItemRecord(
        row_id=str(_child_text(node, "STT") or idx),
        page=1,
        sku=text_field(sku_raw, normalize_identifier(sku_raw) if sku_raw else None, f"{base}/MHHDVu"),
        description=text_field(desc_raw, desc_raw, f"{base}/THHDVu"),
        uom=text_field(uom_raw, normalize_uom(uom_raw) if uom_raw else None, f"{base}/DVTinh"),
        quantity=decimal_field(qty_raw, _dec(qty_raw), f"{base}/SLuong"),
        unit_price=decimal_field(price_raw, _dec(price_raw), f"{base}/DGia"),
        discount_rate=decimal_field(disc_rate_raw, _dec(disc_rate_raw), f"{base}/TLCKhau"),
        discount_amount=decimal_field(disc_amt_raw, _dec(disc_amt_raw), f"{base}/STCKhau"),
        line_amount=decimal_field(amt_raw, _dec(amt_raw), f"{base}/ThTien"),
        vat_rate=decimal_field(vat_rate_raw, _dec(vat_rate_raw), f"{base}/TSuat"),
        vat_amount=decimal_field(vat_amt_raw, _dec(vat_amt_raw), f"{base}/TThue"),
    )


def parse_invoice_xml(xml_bytes: bytes, document_id: str = "xml-doc") -> InvoiceDocument:
    """Safely parse invoice XML into canonical InvoiceDocument (no authenticity claim)."""
    try:
        root = SafeET.fromstring(xml_bytes, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise XmlSecurityError(f"Blocked unsafe XML payload: {exc}") from exc
    except SafeET.ParseError as exc:
        raise XmlSecurityError(f"Malformed XML payload: {exc}") from exc

    dl = _find_child(root, "DLHDon")
    tt = _find_child(dl, "TTChung")
    nd = _find_child(dl, "NDHDon")
    version = _child_text(tt, "PBan") or ""
    if version not in supported_xml_versions():
        raise UnsupportedXmlVersionError(f"Unsupported XML version: '{version}'")

    seller = _find_child(nd, "NBan")
    buyer = _find_child(nd, "NMua")
    totals = _find_child(nd, "TToan")
    items_parent = _find_child(nd, "DSHHDVu")
    item_nodes = list(items_parent) if items_parent is not None else []
    lines = [_parse_line(i, n) for i, n in enumerate(item_nodes, start=1) if _local_tag(n.tag) == "HHDVu"]

    inv_num = _child_text(tt, "SHDon")
    seller_mst = _child_text(seller, "MST")
    buyer_mst = _child_text(buyer, "MST")
    po_ref = _child_text(tt, "SoPO")
    sub_raw = _child_text(totals, "TgTCThue")
    tax_raw = _child_text(totals, "TgTThue")
    tot_raw = _child_text(totals, "TgTTTBSo")

    return InvoiceDocument(
        document_id=document_id,
        route=DocumentRoute.XML,
        xml_version=version,
        authenticity_verified=False,
        invoice_form=text_field(_child_text(tt, "KHMSHDon"), _child_text(tt, "KHMSHDon"), "/HDon/DLHDon/TTChung/KHMSHDon"),
        invoice_series=text_field(_child_text(tt, "KHHDon"), _child_text(tt, "KHHDon"), "/HDon/DLHDon/TTChung/KHHDon"),
        invoice_number=text_field(inv_num, normalize_identifier(inv_num) if inv_num else None, "/HDon/DLHDon/TTChung/SHDon"),
        invoice_date=text_field(_child_text(tt, "NLap"), _child_text(tt, "NLap"), "/HDon/DLHDon/TTChung/NLap"),
        currency=text_field(_child_text(tt, "DVTTe"), _child_text(tt, "DVTTe"), "/HDon/DLHDon/TTChung/DVTTe"),
        po_reference=text_field(po_ref, normalize_identifier(po_ref) if po_ref else None, "/HDon/DLHDon/TTChung/SoPO"),
        seller_name=text_field(_child_text(seller, "Ten"), _child_text(seller, "Ten"), "/HDon/DLHDon/NDHDon/NBan/Ten"),
        seller_tax_id=text_field(seller_mst, normalize_identifier(seller_mst) if seller_mst else None, "/HDon/DLHDon/NDHDon/NBan/MST"),
        buyer_name=text_field(_child_text(buyer, "Ten"), _child_text(buyer, "Ten"), "/HDon/DLHDon/NDHDon/NMua/Ten"),
        buyer_tax_id=text_field(buyer_mst, normalize_identifier(buyer_mst) if buyer_mst else None, "/HDon/DLHDon/NDHDon/NMua/MST"),
        subtotal_amount=decimal_field(sub_raw, _dec(sub_raw), "/HDon/DLHDon/NDHDon/TToan/TgTCThue"),
        total_tax_amount=decimal_field(tax_raw, _dec(tax_raw), "/HDon/DLHDon/NDHDon/TToan/TgTThue"),
        total_amount=decimal_field(tot_raw, _dec(tot_raw), "/HDon/DLHDon/NDHDon/TToan/TgTTTBSo"),
        line_items=lines,
        validation_flags=["XML_SIGNATURE_UNVERIFIED"],
    )
