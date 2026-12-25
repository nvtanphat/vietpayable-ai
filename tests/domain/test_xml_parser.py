"""Unit tests for XXE-safe XML invoice parsing and version checks."""

from decimal import Decimal

import pytest

from domain.xml_parser import UnsupportedXmlVersionError, XmlSecurityError, parse_invoice_xml

SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<HDon xmlns="urn:vietpayable:synthetic-einvoice:2.1.1">
  <DLHDon>
    <TTChung>
      <PBan>2.1.1</PBan>
      <KHMSHDon>1</KHMSHDon>
      <KHHDon>C26TAA</KHHDon>
      <SHDon>0000042</SHDon>
      <NLap>2026-06-15</NLap>
      <DVTTe>VND</DVTTe>
      <SoPO>PO-00012</SoPO>
    </TTChung>
    <NDHDon>
      <NBan><Ten>Cong ty Co khi ABC</Ten><MST>0102030405</MST></NBan>
      <NMua><Ten>Cong ty San xuat XYZ</Ten><MST>0309988776</MST></NMua>
      <DSHHDVu>
        <HHDVu>
          <STT>1</STT>
          <MHHDVu>BRG-6205</MHHDVu>
          <THHDVu>Vòng bi 6205</THHDVu>
          <DVTinh>cai</DVTinh>
          <SLuong>10.000</SLuong>
          <DGia>150000</DGia>
          <TLCKhau>0</TLCKhau>
          <ThTien>1500000</ThTien>
          <TSuat>0.08</TSuat>
        </HHDVu>
      </DSHHDVu>
      <TToan>
        <TgTCThue>1500000</TgTCThue>
        <TgTThue>120000</TgTThue>
        <TgTTTBSo>1620000</TgTTTBSo>
      </TToan>
    </NDHDon>
  </DLHDon>
</HDon>
"""


def test_parse_valid_synthetic_xml_preserves_leading_zeros_and_paths() -> None:
    doc = parse_invoice_xml(SAMPLE_XML.encode("utf-8"))
    assert doc.invoice_number.raw == "0000042"
    assert doc.invoice_number.evidence.xml_path is not None
    assert doc.seller_tax_id.raw == "0102030405"
    assert doc.po_reference.raw == "PO-00012"
    assert doc.line_items[0].quantity.normalized == Decimal("10.000")
    assert doc.total_amount.normalized == Decimal("1620000")
    assert doc.authenticity_verified is False


def test_parse_xml_blocks_xxe_entity_expansion() -> None:
    evil = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        "<HDon><DLHDon><TTChung><PBan>2.1.1</PBan><SHDon>&xxe;</SHDon></TTChung></DLHDon></HDon>"
    )
    with pytest.raises(XmlSecurityError):
        parse_invoice_xml(evil.encode("utf-8"))


def test_parse_xml_blocks_unsupported_version() -> None:
    bad_ver = SAMPLE_XML.replace("<PBan>2.1.1</PBan>", "<PBan>9.9.9</PBan>")
    with pytest.raises(UnsupportedXmlVersionError):
        parse_invoice_xml(bad_ver.encode("utf-8"))
